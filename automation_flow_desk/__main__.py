"""automation-flow-desk                     the console app
automation-flow-desk list                every order and its step states
automation-flow-desk run <order> [step]  run a step without the app (the order's next step by default; or recheck)"""
import sys

from . import steps, store


def main(argv):
    if not argv:
        from .app import main as app_main
        return app_main()
    if argv[0] == "list":
        for o in store.all_orders():
            states = " ".join(f"{s}:{o.step(s)['state']}" for s in store.STEPS)
            print(f"{o.slug:40} {o.get('platform'):7} {o.get('tier'):9} {states}")
        return 0
    if argv[0] == "run" and len(argv) >= 2:
        o = store.load(argv[1])
        step = argv[2] if len(argv) > 2 else o.current_step
        def log(line):
            print(line)
            o.log(line)
        r = steps.RUN[step](o, log=log)
        for title, text in r["messages"]:
            print(f"\n── {title} ──\n{text}")
        return 0 if r["state"] in ("done", "waiting") else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
