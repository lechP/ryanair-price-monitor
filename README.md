# ryanair-price-monitor

Checks the price of specific Ryanair and Wizz Air return or one-way trips several times a day and sends the result to a phone.

Prices come from Ryanair's unofficial fare-finder API (`services-api.ryanair.com/farfnd/v4/oneWayFares`) through the [`ryanair-py`](https://pypi.org/project/ryanair-py/) library. Each leg is priced as the cheapest one-way fare on its date, and the total is the sum of both legs. These are cached fares, so they can differ slightly from the price shown at booking.

Wizz Air fares come from its website's unofficial `search/timetableV2` endpoint through the [`Flywizz`](https://pypi.org/project/Flywizz/) library: one call per trip covers both legs, and each leg is the cheapest WIZZ Discount Club fare of the day (membership is assumed; regular fares are higher). Wizz Air quotes a fare in the departure station's currency; a leg in another currency than the configured one is converted with the National Bank of Poland mid rate ([api.nbp.pl](https://api.nbp.pl), table A), and the notification shows the original fare in brackets. Wizz Air gives no flight number there, so legs are labelled `W6`.

## Status

- [x] Local price check
- [x] Notifications via [ntfy.sh](https://ntfy.sh)
- [x] AWS Lambda + EventBridge Scheduler (every 2 hours, 08:00–20:00 Europe/Warsaw), defined in Terraform
- [x] First deployment
- [x] Price history and threshold-based notifications with a daily summary

## Configuration

Trips are defined in [config/trips.json](config/trips.json): currency plus a list of trips with `origin`, `destination`, `outbound_date` and `inbound_date` (IATA codes, ISO dates).

Set `"airline": "wizzair"` on a trip to price it with Wizz Air (default `ryanair`). Wizz Air trips are stored under a `wizzair-` prefixed key.

Omit `inbound_date` for a one-way trip: only the `origin` → `destination` flight on `outbound_date` is priced, and its fare is the total. To watch only the way back of a trip, configure it as a one-way trip from the destination.

`notify_min_change_abs` (default 10) and `notify_min_change_pct` (default 2) set the notification thresholds. They can be set at the top level or overridden per trip.

Optional per-trip `target_price` (in the configured currency) enables a target alert, see below.

## Notification rules (Lambda)

Each scheduled check:

1. Fetches the current total for each trip.
2. Stores a history record in DynamoDB whenever the total differs from the previous check.
3. Sends a notification when the total moved by at least `notify_min_change_abs` **or** at least `notify_min_change_pct` percent compared with the **last notified** price, in either direction. Comparing with the last notification (not the last check) means slow drifts add up and eventually notify.
4. Always notifies on the first check of a trip and when a fare disappears or comes back.
5. If the trip has a `target_price`, sends an **urgent** alert (`Target hit: WRO-AGP 489.00 PLN (target 500.00)`, 🎯 tag) when the total drops to or below the target, and a normal `Back above target` notification when it rises above it again, both regardless of thresholds. Only crossings alert: while the price stays below the target, the usual thresholds apply and those notifications are high priority with `[below target]` in the title. A missing fare does not count as a crossing. A target hit at summary time is sent as the alert and the trip still appears in the summary.

The run at `daily_summary_hour` (default 21:00 Europe/Warsaw) sends one low-priority daily summary for all trips instead of threshold notifications. Its title counts the trips and those below target; each trip gets two lines, in config order:

```
🇵🇱 WRO-AGP 🇪🇸: 642.18 PLN (-18.40, -2.8%)
Last 24h: 630.05–660.58 PLN · target: 500.00 (+142.18)
```

The change is measured from the last notification, 🎯 marks a trip at or below its target, and ⚠️ a missing fare. It confirms the monitor is alive on quiet days, and later thresholds are measured from the summarised price. Force one with:

```bash
aws lambda invoke --region eu-central-1 --function-name ryanair-price-monitor --cli-binary-format raw-in-base64-out --payload '{"daily_summary": true}' /dev/stdout
```

The local CLI is stateless: it always prints the price and, with `--notify`, always sends it.

## Local usage

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run python -m ryanair_price_monitor.cli
uv run python -m ryanair_price_monitor.cli --config path/to/trips.json
```

Example output:

```
WRO-AGP January 2027
Out: WRO->AGP 2027-01-14 16:45 FR 2582 316.71 PLN
Back: AGP->WRO 2027-01-21 21:05 FR 2581 211.12 PLN
Total: 527.83 PLN
```

## Notifications (ntfy)

1. Pick a hard-to-guess topic name, e.g. `python3 -c "import secrets; print('ryanair-' + secrets.token_urlsafe(16))"`. Anyone who knows the topic can read and post to it, so keep it out of the repository.
2. Install the ntfy app on the phone and subscribe to that topic on `ntfy.sh`.
3. Put the topic in `.env` in the repository root (copy `.env.example` if `.env` does not exist; `.env` is gitignored):

```
NTFY_TOPIC=<your-topic>
```

4. Send the current prices with [scripts/send-test-notification.sh](scripts/send-test-notification.sh) (run it from the IDE or a terminal):

```bash
./scripts/send-test-notification.sh
```

Each trip becomes one notification titled `🇵🇱 WRO-AGP 🇪🇸: 527.83 PLN`; the flags come from the airport list bundled with `ryanair-py` (an unknown airport gets no flag); the body has one line per leg (date, time, flight number, fare), the distance to the target price if set, and the last notified price. Notifications have no buttons or links. If a leg has no fare, the notification is sent with high priority.

Messages are published as JSON to the server root, so titles can carry emoji.

Optional variables: `NTFY_SERVER` (default `https://ntfy.sh`) and `NTFY_TOKEN` (bearer token for a protected topic or a self-hosted server).

## AWS deployment

Infrastructure lives in [infra/](infra/) (Terraform, region `eu-central-1`):

- Lambda `ryanair-price-monitor` (Python 3.12, arm64) running `ryanair_price_monitor.handler.lambda_handler`, with Lambda retries disabled.
- EventBridge Scheduler `cron(0 8-20/2 * * ? *)` in `Europe/Warsaw`: 08:00, 10:00, …, 20:00, no retries.
- DynamoDB table `ryanair-price-monitor` (on-demand, point-in-time recovery, deletion protection) with price history and per-trip notification state.
- CloudWatch log group with 14-day retention; each check logs one JSON line with the price and the action taken (`notified`, `silent`, `summary`, `target_hit`, `target_lost`).
- IAM roles for the Lambda (logs, read two SSM parameters, read/write the table) and the scheduler (invoke the Lambda).

Prices go to the ntfy topic in SSM parameter `/ryanair-price-monitor/ntfy-topic`. Any failure goes to a separate topic in `/ryanair-price-monitor/ntfy-error-topic` with high priority. Both parameters are created by hand so the topic names never appear in Terraform state.

All commands below assume the private AWS profile:

```bash
export AWS_CONFIG_FILE=~/.aws/private-config AWS_PROFILE=<profile>
aws sts get-caller-identity
```

### One-time setup

1. Create the state bucket (local state, kept in `infra/bootstrap/`):

```bash
terraform -chdir=infra/bootstrap init
terraform -chdir=infra/bootstrap apply
terraform -chdir=infra/bootstrap output -raw backend_config > infra/backend.hcl
```

2. Create both ntfy topic parameters (subscribe to both topics in the phone app):

```bash
aws ssm put-parameter --region eu-central-1 --type SecureString --name /ryanair-price-monitor/ntfy-topic --value '<price-topic>'
aws ssm put-parameter --region eu-central-1 --type SecureString --name /ryanair-price-monitor/ntfy-error-topic --value '<error-topic>'
```

3. Initialise the main stack:

```bash
terraform -chdir=infra init -backend-config=backend.hcl
```

### Deploy

```bash
./scripts/build-lambda.sh
terraform -chdir=infra apply
```

Changing [config/trips.json](config/trips.json) requires the same two commands.

### Manual check

```bash
aws lambda invoke --region eu-central-1 --function-name ryanair-price-monitor /dev/stdout
aws logs tail --region eu-central-1 /aws/lambda/ryanair-price-monitor --since 1h
```

## Tests

```bash
uv run pytest
```
