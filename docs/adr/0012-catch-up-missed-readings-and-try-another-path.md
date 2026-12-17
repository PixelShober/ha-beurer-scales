# Missed readings are caught up, and a hanging path is abandoned for another

Seen on a BF990 through ESPHome proxies (2026-12): a connect through one proxy sometimes hangs without an error until the session's budget runs out. The BF990 sleeps ~15 s after a weigh-in, so the reading stayed on the scale and was discarded as backlog (ADR 0005) at the next day's sync. Days went missing.

Two changes:

1. **Another path.** Each connect gets `CONNECT_TIMEOUT` (8 s; working paths connect in 1–6 s). A path that hangs or fails is given up on and the connect is repeated once. habluetooth counts the abandoned connect against that path, so the repeat goes through another proxy if one hears the scale.
2. **Catch-up.** A backlog reading is still imported if it is newer than the newest reading of that scale user that reached its entities before, and at most `CATCH_UP_AGE` (7 days) old. Such a reading was missed by a failed sync; it cannot be left over from before HA managed the scale user. A scale user HA has never synced has no newest reading, so ADR 0005 applies to it unchanged. Guessed readings stay discarded (ADR 0006).

Readings are now handled oldest first whatever order the scale sends them in (the BF990 sends the newest first), so the entities end on the newest reading. As ADR 0005 says, HA can't back-date entity states: a caught-up reading shows with the sync's time in the history; its weigh-in time is in the **Last reading** sensor, and it is sent to Garmin Connect with its own timestamp.

**Statistics.** A caught-up reading's values are also imported into its sensors' long-term statistics for the hour it was taken (`recorder` source, mean = min = max = the value), so statistics graphs show it on its own day. The recorder is an after-dependency; without it nothing is imported.
