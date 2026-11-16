from __future__ import annotations

import argparse
import json


def main():
    p = argparse.ArgumentParser(description="Industrial maintenance simulation extensions")
    sub = p.add_subparsers(dest="command", required=True)
    for name in ["doctor", "audit-upstream"]:
        q = sub.add_parser(name)
        q.add_argument("--output", required=True)
    q = sub.add_parser("probe-api")
    q.add_argument("--output-dir", required=True)
    q = sub.add_parser("probe-streaming")
    q.add_argument("--output-dir", required=True)
    q = sub.add_parser("probe-context")
    q.add_argument("--output-dir", required=True)
    q = sub.add_parser("mcp-smoke")
    q.add_argument("--output-dir", required=True)
    q = sub.add_parser("native-baseline")
    q.add_argument("--output-dir", required=True)
    q = sub.add_parser("init-baseline")
    q.add_argument("--run-id", required=True)
    q.add_argument("--output", required=True)
    q=sub.add_parser('run')
    q.add_argument('--run-id',required=True);q.add_argument('--message',required=True)
    q.add_argument('--kind',choices=['query','draft','workorder','maintenance'],required=True)
    q.add_argument('--allow-effects',nargs='*',default=[]);q.add_argument('--rag-device',choices=['cpu','cuda:0'],default='cpu')
    q.add_argument('--rag-corpus')
    q=sub.add_parser('resume')
    q.add_argument('--run-id',required=True);q.add_argument('--message',required=True)
    q.add_argument('--new-goal');q.add_argument('--kind',choices=['query','draft','workorder','maintenance'])
    q.add_argument('--approve',action='store_true');q.add_argument('--cancel',action='store_true');q.add_argument('--rag-device',choices=['cpu','cuda:0'],default='cpu')
    q.add_argument('--rag-corpus')
    q=sub.add_parser('reset')
    q.add_argument('--run-id',required=True);q.add_argument('--confirm-run-id',required=True);q.add_argument('--reset-id',required=True)
    args = p.parse_args()
    if args.command in {'run','resume'}:
        from .environment.run import RunEnvironment
        from .runtime import Runtime
        from .rag.client import RagClient
        from .state.protocol import user_message
        if args.command=='run':
            store,sim=RunEnvironment(args.run_id).initialize({'scenario_version':'scenario_v1','model_version':'rule_chiller_v1','seed':0,'responds_to_cleaning':True,'inspection_finding':'synthetic fouling','delay_ticks':0})
            store.close();sim.close()
        rag=RagClient(device=args.rag_device,corpus=args.rag_corpus);runner=Runtime(args.run_id,rag=rag)
        try:
            if args.command=='run':runner.bootstrap_task(args.message,args.kind,args.allow_effects)
            elif args.approve or args.cancel:runner.approve_pending(args.message,cancel=args.cancel)
            else:
                if args.kind and args.new_goal is None:raise ValueError('--kind change requires explicit --new-goal')
                permissions=[] if args.kind in {'query','draft'} else None
                user_message(runner.store,'task',args.message,new_goal=args.new_goal,new_permissions=permissions)
                if args.kind:
                    runner.spec['kind']=args.kind;runner.env._write(runner.env.root/'task_spec.json',runner.spec)
            result=runner.run()
        finally:runner.close();rag.close()
    elif args.command=='reset':
        from .environment.run import RunEnvironment
        result=RunEnvironment(args.run_id).reset(confirm_run_id=args.confirm_run_id,reset_id=args.reset_id)
    elif args.command == "doctor":
        from .audit import doctor
        result = doctor(args.output)
    elif args.command == "audit-upstream":
        from .audit import audit_upstream
        result = audit_upstream(args.output)
    elif args.command == "probe-api":
        from .provider import probe_api
        result = probe_api(args.output_dir)
    elif args.command == "probe-streaming":
        from .provider import probe_streaming
        result = probe_streaming(args.output_dir)
    elif args.command == "probe-context":
        from .provider import probe_context
        result = probe_context(args.output_dir)
    elif args.command == "mcp-smoke":
        import asyncio
        from .native import mcp_smoke
        result = asyncio.run(mcp_smoke(args.output_dir))
    elif args.command == "init-baseline":
        from .native import initialize_baseline
        result = initialize_baseline(args.output, args.run_id)
    elif args.command == "native-baseline":
        import asyncio
        from .native import native_baseline
        result = asyncio.run(native_baseline(args.output_dir))
    print(json.dumps(result, ensure_ascii=False, indent=2))
