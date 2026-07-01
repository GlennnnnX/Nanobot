# Benchmark Run Summary

- build_timestamp_utc: `2026-07-01T08:09:19.288985+00:00`
- total_results: `100`
- total_scores: `100`
- results: `/tmp/nanobot_mixed_100_incremental_20260701_140746/results.jsonl`
- scores: `/tmp/nanobot_mixed_100_incremental_20260701_140746/scores.jsonl`

## Source Counts

| name | count |
|---|---:|
| bird_interact | 14 |
| exathlon | 14 |
| petshop | 15 |
| private_telecom | 15 |
| tablebench | 14 |
| timeseries_exam | 14 |
| ts_skill | 14 |

## Run Status Counts

| name | count |
|---|---:|
| failed | 34 |
| ok | 66 |

## Run Error Counts

| name | count |
|---|---:|
| none | 66 |
| timeout | 34 |

## Score Counts

| name | count |
|---|---:|
| fail | 43 |
| needs_review | 38 |
| pass | 19 |

## Source Run Matrix

| source | total | ok | failed | fail | needs_review | pass |
|---|---:|---:|---:|---:|---:|---:|
| bird_interact | 14 | 4 | 10 | 10 | 4 | 0 |
| exathlon | 14 | 5 | 9 | 9 | 5 | 0 |
| petshop | 15 | 15 | 0 | 0 | 0 | 15 |
| private_telecom | 15 | 9 | 6 | 13 | 0 | 2 |
| tablebench | 14 | 14 | 0 | 0 | 14 | 0 |
| timeseries_exam | 14 | 7 | 7 | 9 | 3 | 2 |
| ts_skill | 14 | 12 | 2 | 2 | 12 | 0 |

## Runner Failure Examples

- `timeseries_exam:timeseries_exam_21` source=`timeseries_exam` run_error=`timeout` score=`fail` reason=runner failed: timeout
- `timeseries_exam:timeseries_exam_23` source=`timeseries_exam` run_error=`timeout` score=`fail` reason=runner failed: timeout
- `timeseries_exam:timeseries_exam_27` source=`timeseries_exam` run_error=`timeout` score=`fail` reason=runner failed: timeout
- `timeseries_exam:timeseries_exam_5` source=`timeseries_exam` run_error=`timeout` score=`fail` reason=runner failed: timeout
- `timeseries_exam:timeseries_exam_6` source=`timeseries_exam` run_error=`timeout` score=`fail` reason=runner failed: timeout
- `timeseries_exam:timeseries_exam_8` source=`timeseries_exam` run_error=`timeout` score=`fail` reason=runner failed: timeout
- `timeseries_exam:timeseries_exam_9` source=`timeseries_exam` run_error=`timeout` score=`fail` reason=runner failed: timeout
- `bird_interact:alien_10` source=`bird_interact` run_error=`timeout` score=`fail` reason=runner failed: timeout
- `bird_interact:alien_2` source=`bird_interact` run_error=`timeout` score=`fail` reason=runner failed: timeout
- `bird_interact:alien_5` source=`bird_interact` run_error=`timeout` score=`fail` reason=runner failed: timeout
- `bird_interact:alien_M_1` source=`bird_interact` run_error=`timeout` score=`fail` reason=runner failed: timeout
- `bird_interact:alien_M_4` source=`bird_interact` run_error=`timeout` score=`fail` reason=runner failed: timeout
- `bird_interact:archeology_1` source=`bird_interact` run_error=`timeout` score=`fail` reason=runner failed: timeout
- `bird_interact:archeology_3` source=`bird_interact` run_error=`timeout` score=`fail` reason=runner failed: timeout
- `bird_interact:archeology_4` source=`bird_interact` run_error=`timeout` score=`fail` reason=runner failed: timeout
- `bird_interact:archeology_9` source=`bird_interact` run_error=`timeout` score=`fail` reason=runner failed: timeout
- `bird_interact:archeology_M_5` source=`bird_interact` run_error=`timeout` score=`fail` reason=runner failed: timeout
- `exathlon:2_1_100000_60:1` source=`exathlon` run_error=`timeout` score=`fail` reason=runner failed: timeout
- `exathlon:2_1_100000_60:2` source=`exathlon` run_error=`timeout` score=`fail` reason=runner failed: timeout
- `exathlon:4_1_100000_61:5` source=`exathlon` run_error=`timeout` score=`fail` reason=runner failed: timeout
