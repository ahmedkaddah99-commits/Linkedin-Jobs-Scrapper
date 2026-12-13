# Webshare capacity decision, 13 December 2026

**Keep the current rotating pool.** No new plan, residential traffic or billing changes. Direct requests worked on the sampled official APIs and were quicker in the development panel. Continue direct access where reliable. The verified-employer batch and availability workers use Webshare when configured. LinkedIn and the older employer list have owner pause markers.

The VPS worker environment supplied WEBSHARE_API_KEY. The pool API listed 100 members. A single bounded pass at two concurrent checks returned a public exit on 100 of 100 via ipify. A separate staged process rotated three members with no transport failures, retries, quarantine or target throttling. One request per member cannot estimate individual sustained performance. For privacy, neither member addresses nor authenticated URLs are retained.

| Endpoint | Status | Listings | Wire body bytes | VPS ms | Development proxied / direct ms |
|---|---:|---:|---:|---:|---:|
| Greenhouse Stripe listing | 200 | 732 | 457383 | 3022 | 4531 / 2000 |
| Ashby Linear | 200 | 30 | 426635 | 1914 | 4907 / 2218 |
| Lever Spotify limited listing | 200 | 0 | 2 | 9446 | 3672 / 2406 |

The combined 884020 bytes and 3 requests returned 762 listing observations, about 1160 bytes and 0.00394 requests per listing. These are not per-admitted-job costs. Empty Spotify is an inconclusive board. A past LinkedIn 429 and Indeed 403 are target restrictions. Honor cooldowns and exclude them from proxy-failure counts.

Before restart, priority round 132 had 207 completed, 24 failed, 40 pending and 4 interrupted employers. Round 131 saw 231 of 275 employers yield 15667 usable observations and 6176 focus candidates. The last six full rounds took 11697.5 to 13112.4 seconds. Use four hours as an operating freshness threshold, leaving about 10% above the slowest of these rounds. At 55 batches of five per round, six rounds per day and 500 requests per batch the ceiling is 165000 attempts/day before availability. This is a safety ceiling, not a forecast. A 256 MiB byte ceiling per batch alone would permit 82.5 GiB/day. Do not equate that ceiling with a plan allowance.

## Production batches

| Employers attempted | HTTP attempts | Response bytes | Retries / 429 | Elapsed s | Max ready wait s |
|---:|---:|---:|---:|---:|---:|
| n/a | 95 | 4779840 | 0 / 0 | 66.22 | 2.29 |
| n/a | 89 | 9097551 | 0 / 0 | 104.67 | 10.02 |
| 4 | 500 | 5383591 | 0 / 0 | 397.40 | 101.46 |
| 5 | 500 | 63985848 | 0 / 0 | 434.87 | 129.23 |

The last two batches coincided with database cleanup. Both hit the HTTP cap and reported 100 eligible exits with zero transport failures. The 1,184 attempts across these four samples moved 83,246,830 body bytes. At that mix and 330 batches/day, collection alone would use about 6.87 GB/day or 268 GB per 30 days with 30% reserve. This sensitivity check excludes availability, headers and tunnel traffic. The largest batch dominates, so it cannot predict a billing month. Investigate import contention before purchasing capacity. One live availability pass used 137 HTTP attempts, two retries and 7,001,043 bytes for 120 checks. Three routes cooled and 97 stayed eligible. No billing operation was performed.

After compaction, another batch used 56 attempts and 10,936,219 bytes in 49.38 seconds with 7.88 seconds maximum wait. A capped batch used 500 attempts and 16,879,446 bytes in 325.2 seconds with 6.48 seconds wait. Another five-employer batch used 389 attempts, 3,705,369 bytes, one transport failure and one retry, with 99 exits eligible and one cooling. There were zero target throttles. The next observed capped batch showed all 100 eligible and 43,818,054 bytes. No individual address or credential was logged. Per-member long-run success rates and the account allowance remain unmeasured.

The 16:50 production batch used 186 requests, 15,638,805 body bytes and 130.60 seconds. Four imports stored 138 distinct source IDs. That is 1.35 requests and 113,325 body bytes per imported observation, including the cost of the fifth employer. These are observations before paid admission. Three employers were complete and two partial. All 100 routes were eligible with no retries or throttles. The preceding availability sample showed 99 eligible and one cooling. Across processes, the shared cooldown store now preserves source holds and route failures. The live paired direct control returned 731 Greenhouse and 30 Ashby listings.

## Full registry round and last three batches

Round 133 took 3 h 58 min 45 s, including deployment interruptions. It finished all 275 attempts with usable jobs at 221 employers and 81 complete results. The journal contained 35 request-budget errors including retries of interrupted sources. The registry classified 83 of 94 embedded HTML boards as partial, along with 32 of 51 Workday boards and 29 of 65 SuccessFactors HTML boards. These are source coverage limits. A broader pool would not raise the shared request ceiling or establish missing pagination evidence.

The final 11 employers used 315 attempts and 54,957,674 body bytes. The three batches reported 99, 100 and 100 eligible members. One transport failure, one retry, zero throttles and maximum ready wait 9.47 seconds. Ten committed imports accounted for 430 observations, including 429 reuses. That is 0.73 attempts and about 128 kB per focused observation. These numbers include shared listing costs, exclude other workers and do not estimate cost per newly published job. The round spans different releases. Earlier batch totals were overwritten before journal aggregation was deployed.

## Decision thresholds

- Investigate if fewer than 70% of listed routes are eligible for 15 minutes, failover exceeds 10% on 200 attempts over one hour or any durable batch waits over an hour. Check provider authentication, tunnel errors, DNS, export freshness and HTTP status separately. One failed route receives a two-minute quarantine.
- Consider count only after three consecutive complete rounds over four hours, backlog increasing by more than 500 publication decisions/hour, and over 30% of routes cooling for at least 30 minutes per round with independently verified transport failures. With 12 global slots and two per host, 70 healthy exits already exceed concurrent demand. For measured rate R successful requests/min and sustainable per-route yield Y, size to ceil(1.3 R / Y), measured on at least 1000 attempts per source across three rounds. Fix collector, gate, account or CPU limits first.
- Investigate source-specific residential only when the permitted target persistently rejects over 20% of at least 200 attempts across three rounds, independent direct and datacenter comparisons implicate route reputation, and unrelated targets remain healthy. Never route around a target cooldown or owner pause. Use both upgrades only when both independent conditions hold. Any paid experiment needs separate authorization.
- Alert on projected usage above 80% of the actual allowance. A 30-day requirement is 1.3 times measured daily p95 transferred GB times 30, including retries, request overhead and details. A 250 GB allowance would support 6.41 GB/day with that reserve. The account's invoice, actual allowance and sustained workload distribution are unverified. No reliable upgrade date follows.

[Webshare server pricing](https://www.webshare.io/pricing) displayed 100 for $2.99/month and 250 for $7.47/month, with 250 GB to unlimited options. [Rotating residential pricing](https://www.webshare.io/residential-proxy) displayed 1 GB for $3.50/month and 10 GB for $27.50/month. Public prices are reference points. No purchase was made.
