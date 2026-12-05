"""Options history from ThetaData (DATA-PLAN-2026-12-05, sets A-C), stored on the Mac under ``~/OptionsData/thetadata``.

Owner decision 2026-12-05 ("do what you think is best"; ThetaData Options Standard, the owner buys and types the key).
Standalone: the v1 trading path never imports this package, and research data never feeds an order or a fill.
Run by launchd every 15 minutes (``com.optionsplatform.optionsdata``, installed by ``deploy/setup_optionsdata_mac.sh``):

    python -m optplat.optionsdata run          # one batch of at most ~14 minutes
    python -m optplat.optionsdata status       # aggregates only
    python -m optplat.optionsdata check-day SPY 2024-03-15   # setup test: counts only, writes nothing

Licence (ThetaData subscriber agreement): personal use only. Raw rows never leave the Mac: not the repo, not cloud
storage, not any chat or tool output. Everything this package prints or writes outside the data folder is an aggregate.
"""
