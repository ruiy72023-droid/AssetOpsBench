"""Offline upstream-compatible evaluation of closed system-agent operations."""
import argparse
import json
from industrial_agent.normal_scoring_20261117 import RUNTIME_EVIDENCE_SCORING, STRICT_SCORING
from industrial_agent.system_agents.upstream import evaluate_operation


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--operation', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--review', help='Optional existing, independently accepted whole-episode review. Never invokes a model.')
    parser.add_argument('--scoring-version', choices=(STRICT_SCORING, RUNTIME_EVIDENCE_SCORING),
                        help='Optional scoring version for offline comparison against the recorded run.')
    args = parser.parse_args()
    result = evaluate_operation(args.operation, args.output, review_path=args.review, scoring_version=args.scoring_version)
    print(json.dumps({'coverage': result['execution_coverage'], 'report': args.output + '/report.json'}))


if __name__ == '__main__':
    main()
