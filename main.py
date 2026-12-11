"""Investeringsagenter – startpunkt.

    python main.py run                 # en hel cykel: 02 → 03 → 05 → 01 → 04 → 00
    python main.py daemon              # dygnet runt (agent 04 schemalägger, veckomejl söndag 10:00)
    python main.py agent 05            # kör en enskild agent
    python main.py veckorapport        # bygg veckorapporten nu (skickar mejl om --skicka)
    python main.py testmejl            # kontrollera e-postinställningarna
    python main.py status              # visa agenternas hälsa
    python main.py kontroll            # testa alla API:er och inställningar
    python main.py terminal            # öppna terminalen på http://localhost:8050
    python main.py daemon --terminal   # agenterna dygnet runt + terminalen
    Lägg till --demo för syntetisk data utan nätverk.
"""
from __future__ import annotations

import argparse
import sys

from agents import AGENTS
from agents.agent_04_drift import PIPELINE, Supervisor
from core.base_agent import Context
from core.bus import MessageBus
from core.config import load_config
from core.logging_setup import setup_logging
from core.storage import Storage


def load_dotenv(path=None) -> None:
    """Läser .env (EMAIL_USER, EMAIL_APP_PASSWORD …) utan extra beroenden."""
    import os
    from core.config import PROJECT_ROOT
    p = path or PROJECT_ROOT / ".env"
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def build_context(args) -> Context:
    load_dotenv()
    cfg = load_config(args.config, demo=True if args.demo else None)
    setup_logging(cfg.path("general.log_dir"))
    store = Storage(cfg.path("general.db_path"))
    return Context(cfg, store, MessageBus(store))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Investeringsagenter")
    ap.add_argument("--config", default=None)
    ap.add_argument("--demo", action="store_true", help="syntetisk data, inget nätverk")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run")
    d = sub.add_parser("daemon")
    d.add_argument("--terminal", action="store_true", help="starta även terminalen")
    d.add_argument("--host", default="127.0.0.1")
    d.add_argument("--port", type=int, default=8050)
    t = sub.add_parser("terminal")
    t.add_argument("--host", default="127.0.0.1", help="0.0.0.0 = nåbar från andra enheter (sätt TERMINAL_TOKEN)")
    t.add_argument("--port", type=int, default=8050)
    a = sub.add_parser("agent"); a.add_argument("id", choices=sorted(AGENTS))
    v = sub.add_parser("veckorapport"); v.add_argument("--skicka", action="store_true")
    sub.add_parser("testmejl")
    sub.add_parser("status")
    sub.add_parser("kontroll")
    args = ap.parse_args(argv)
    ctx = build_context(args)

    if args.cmd == "run":
        results = [AGENTS[aid](ctx).run() for aid in PIPELINE]
        for r in results:
            print(f"Agent {r.agent_id}: {'OK ' if r.ok else 'FEL'} {r.duration:6.1f}s  {r.error or ''}")
        print(f"\nRapport: {ctx.reports_dir / 'senaste_rapport.html'}")
        return 0 if all(r.ok for r in results) else 1
    if args.cmd == "daemon":
        if args.terminal:
            from terminal.server import serve
            serve(ctx, args.host, args.port, background=True)
        Supervisor(ctx, AGENTS).run_forever()
        return 0
    if args.cmd == "terminal":
        from terminal.server import serve
        serve(ctx, args.host, args.port)
        return 0
    if args.cmd == "agent":
        r = AGENTS[args.id](ctx).run()
        print(r.summary if r.ok else r.error)
        return 0 if r.ok else 1
    if args.cmd == "veckorapport":
        agent = AGENTS["06"](ctx)
        res = agent.step(send=args.skicka)
        if args.skicka:
            ctx.store.job_done("veckorapport")
        print(res)
        return 0
    if args.cmd == "testmejl":
        from core.mailer import send_mail
        to = send_mail(ctx.config, "Test från investeringsagenterna",
                       "<p>E-posten fungerar. Veckorapporten kommer varje söndag kl. 10:00.</p>")
        print(f"Testmejl skickat till {to}")
        return 0
    if args.cmd == "kontroll":
        from core.healthcheck import run_checks
        from core.http import make_session
        return run_checks(ctx.config, make_session(ctx.config.user_agent(), retries=1))
    if args.cmd == "status":
        print(ctx.store.get_heartbeats().to_string(index=False))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
