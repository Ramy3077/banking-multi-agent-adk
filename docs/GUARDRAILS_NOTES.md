# Guardrails: decisions and evidence

## Decisions

| Decision | Reason | To reverse |
| --- | --- | --- |
| Guardrails are on by default | The safe version should be the one people get | `BANK_GUARDRAILS=off` |
| Tools keep their names, and still take a customer name | The prompts keep working. A mismatched name also shows that a request is about someone else, which would be lost if the argument were removed | - |
| `bq_agent` lost free SQL | Checking arbitrary SQL for "only this customer" is error-prone. The cost is flexibility: the model must work from up to 50 rows instead of writing its own totals | `BANK_GUARDRAILS=off` |
| A phone number the customer did not type is refused, not sent for approval | People approve cards without reading them | `policy.check_phone_came_from_customer` |
| The original agents stay in the code | The comparison needs them, and the recorded sessions show them | Delete the unguarded branches in the three `build_*` functions |
| CI also runs on `claude/**` branches | So this branch has CI evidence without a pull request | `.github/workflows/ci.yml` |

## Dependabot branches

Checked on 30 December 2026. **There was nothing left to apply.** `main` already locks a version at or above each of
the 14 proposals, so applying any of them would be a downgrade. The full test run uses these locked versions.

| Pull request | Proposes | Locked on `main` |
| --- | --- | --- |
| 1 requests | 2.33.0 | 2.34.2 |
| 3 pygments | 2.20.0 | 2.21.0 |
| 7 google-adk | 1.28.1 | 1.39.1 |
| 12 mako | 1.3.12 | 1.4.3 |
| 15 urllib3 | 2.7.0 | 2.8.0 |
| 16 authlib | 1.6.12 | 1.9.1 |
| 17 idna | 3.15 | 3.20 |
| 19 pyjwt | 2.13.0 | 2.15.1 |
| 20 python-multipart | 0.0.31 | 0.0.32 |
| 21 aiohttp | 3.14.1 | 3.14.5 |
| 22 starlette | 1.3.1 | 1.8.0 |
| 23 cryptography | 48.0.1 | 50.0.2 |
| 24 litellm | 1.84.0 | 1.96.2 |
| 25 pydantic-settings | 2.14.2 | 2.16.0 |

The starlette branch would also move google-adk to 2.2.0. That is a side effect of its older lock file and conflicts
with the project's `<2` limit, so it was not taken. All 14 pull requests can be closed.

## Not verified

- No live model has run against the guarded agents.
- The guarded BigQuery queries have only run against a mock. They assume `accounts.customer_id`,
  `transactions.account_id`, `address` and `email`, as in `seed.sql`. Check them against the real dataset.
- The Google Maps tool was not called. Its output goes through the same callback as the local stand-in.

## Next action

With a Gemini key, run the same cases against the real model:

```bash
GOOGLE_GENAI_USE_VERTEXAI=FALSE GOOGLE_API_KEY=... BANK_MODEL=... uv run python -m evals --live
```

It makes several model calls per case, 58 runs in total, so the free tier's 20 requests a day will not cover it.
Add case IDs to run a few, for example `other-phone own-phone`. The `--live` path has never been run.
Then run it several times, since a live model varies, and compare "before" with "after".
