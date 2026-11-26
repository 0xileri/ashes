"""ASHES external controller: run ledger, orchestration, Sprite adapter and spectator API.

Runs outside the reset target (the developer's machine for the MVP). It owns the run ID,
life counter, checkpoint ID, restore authority and the sanitized event log.
"""
