# Store checks (adk_crash/store.py), Windows, Python 3.12: no new finding

- Driver faults at every call of one append: all or nothing on both versions and both services, and sending the same events again works when nothing was stored.
  On 2.17.1 Database has no append_events of its own, so there the check sends one event.
- FINDING lines "temp state applied" (2.17.1, Database): temp: state stays in the session after a failed append. Gone on b970fc970.
- "reloaded in another order" (Database): known, google/adk-python issue 8051.
- "stale writer accepted": Sqlite on 2.17.1, fixed on main (dfb5a2d8, issue 8652). Database on both versions, known, open PR 8796.
- Both timestamp checks force equal timestamps. With ADK's own clock 60 appends gave 0 ties.
