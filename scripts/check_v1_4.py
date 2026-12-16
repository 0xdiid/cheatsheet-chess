"""Run the default local benchmark and a simulated-provider authoring lifecycle.

No API key, engine or network is required. The mocked provider checks plumbing;
it does not measure a model. Each game still uses the full default protocol.
"""

import argparse
import json
from pathlib import Path

import chess
import httpx

from chessbench.v13 import author, benchmark, cli, guide, study
from chessbench.v13.baselines import baseline
from chessbench.v13.config import DEFAULTS
from chessbench.v13.provider import Gateway, plan_request
from chessbench.v13.records import file_hash, read_sealed, seal, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=Path('runs/v1_4-validation'))
    args = parser.parse_args()
    root = args.out
    exit_code = cli.main(['compare', 'baseline:first-legal', 'baseline:principles', 'baseline:reference', '--out', str(root / 'default')])
    if exit_code: raise RuntimeError('default baseline comparison failed')
    posts = []
    def handler(request):
        posts.append(json.loads(request.content))
        index = len(posts) - 1
        # A malformed first draft checks that repair is separate from revision.
        raw = 'malformed test fixture' if index == 0 else baseline('principles' if index == 1 else 'reference' if index == 2 else 'first-legal').model_dump_json()
        return httpx.Response(200, json={'id': f'mock-{index}', 'model': 'fixture/workflow', 'provider': 'mock-transport',
            'choices': [{'message': {'content': raw}, 'finish_reason': 'stop'}],
            'usage': {'completion_tokens': 100, 'cost': 0}})
    plan = plan_request({'id': 'fixture/workflow'}, {'endpoints': [{
        'tag': 'fixture/mock', 'status': 0, 'max_completion_tokens': 32768,
        'supported_parameters': ['max_tokens'], 'pricing': {'prompt': 0, 'completion': 0}}]})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        gateway = Gateway(client, api_key='mock-only-not-a-credential')
        trial = cli.model_trial('fixture/workflow', gateway, root / 'mock-authoring', DEFAULTS, 1, cli.protocol_id(DEFAULTS), plan)
        if trial['status'] != 'complete': raise RuntimeError(trial)
        first_posts = len(posts)
        again = cli.model_trial('fixture/workflow', gateway, root / 'mock-authoring', DEFAULTS, 1, cli.protocol_id(DEFAULTS), plan)
        assert again == trial and len(posts) == first_posts
        assert first_posts in (0, 4)  # zero if this validation command resumed
    games = 0
    reports = []
    for path in sorted(root.rglob('report.json')):
        report = read_sealed(path)
        if report.get('version') != '1.4' or report.get('status') != 'complete': continue
        for game in report['games']:
            board = chess.Board(game.get('fen', chess.STARTING_FEN))
            for uci in game.get('opening', []) + game['moves']:
                move = chess.Move.from_uci(uci)
                assert move in board.legal_moves, (path, game['id'], uci)
                board.push(move)
            assert board.fen() == game['final_fen']
            for turn in game['turns']:
                assert turn['effort']['spent'] <= report['settings']['work_per_move']
                assert turn['effort']['imagined_positions'] <= report['settings']['imagined_positions']
            games += 1
        reports.append({'path': str(path), 'sha256': file_hash(path), 'score': report['score']['value']})
    packet = study.prepare(baseline('reference'), root / 'study')
    empty = study.analyse(root / 'study', root / 'study' / 'observations.template.json')
    assert empty['human_validation'] == 'not_measured'
    result = {'kind': 'release-validation-1.4', 'paid_requests': 0, 'real_model_quality_measured': False,
              'mock_provider_requests_this_invocation': len(posts), 'mock_resume_did_not_repeat_requests': True,
              'replayed_games': games, 'reports': reports, 'study': packet, 'human_validation': 'not_measured',
              'script_sha256': file_hash(Path(__file__))}
    write_json(root / 'validation.json', seal(result))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
