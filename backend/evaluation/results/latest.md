# RAG evaluation · 2026-10-30T09:59:39+00:00

35 questions (28 answerable, 7 unanswerable) over 6 documents / 14 pages. Embeddings: `sentence-transformers/all-MiniLM-L6-v2`.

## vector · chunk size 250 (overlap 50) · 14 chunks

| Metric | @1 | @3 | @5 | @8 |
| --- | --- | --- | --- | --- |
| Recall | 86% | 96% | 100% | 100% |
| Hit rate | 86% | 96% | 100% | 100% |
| Precision | 86% | 32% | 20% | 12% |

MRR **0.906** · retrieval latency p50 316.9 ms, p95 477.0 ms

Top-1 accuracy by question type: distractor 100% (n=3), lookup 80% (n=15), paraphrase 90% (n=10)

Not-found threshold sweep (top-1 cosine score):

| RAG_MIN_SCORE | answerable attempted | unanswerable refused | accuracy |
| --- | --- | --- | --- |
| 0.10 | 100% | 0% | 80% |
| 0.15 | 100% | 0% | 80% |
| 0.20 | 100% | 0% | 80% |
| 0.25 | 100% | 0% | 80% |
| 0.30 | 100% | 14% | 83% |
| 0.35 | 100% | 43% | 89% |
| 0.40 | 86% | 57% | 80% |
| 0.45 | 68% | 71% | 69% |

Questions whose best match was not ranked first:

- What was Northwind's total revenue in fiscal year 2025? — rank 5; got northwind-annual-report-2025.pdf p.1 (0.53), forecast-product-manual.pdf p.1 (0.50), competitor-analysis-q4.pdf p.1 (0.48)
- Was the company profitable in 2025? — rank 3; got competitor-analysis-q4.pdf p.1 (0.48), northwind-annual-report-2025.pdf p.1 (0.46), northwind-annual-report-2025.pdf p.2 (0.42)
- How many customers does Northwind have? — rank 2; got forecast-product-manual.pdf p.1 (0.59), northwind-annual-report-2025.pdf p.1 (0.58), forecast-product-manual.pdf p.3 (0.55)
- What revenue target did the board set for next year? — rank 3; got northwind-annual-report-2025.pdf p.2 (0.39), competitor-analysis-q4.pdf p.1 (0.38), northwind-annual-report-2025.pdf p.3 (0.34)

### End-to-end answers · mock `mock-1`

| Answered (answerable) | Facts correct | Grounded | Citation precision | Refused (unanswerable) | p50 | p95 | Tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 100% | 54% | 100% | 86% | 14% | 0.1s | 0.4s | 8393 |

## hybrid · chunk size 250 (overlap 50) · 14 chunks

| Metric | @1 | @3 | @5 | @8 |
| --- | --- | --- | --- | --- |
| Recall | 86% | 93% | 100% | 100% |
| Hit rate | 86% | 93% | 100% | 100% |
| Precision | 86% | 31% | 20% | 12% |

MRR **0.905** · retrieval latency p50 393.4 ms, p95 474.0 ms

Top-1 accuracy by question type: distractor 100% (n=3), lookup 87% (n=15), paraphrase 80% (n=10)

Not-found threshold sweep (top-1 cosine score):

| RAG_MIN_SCORE | answerable attempted | unanswerable refused | accuracy |
| --- | --- | --- | --- |
| 0.10 | 100% | 0% | 80% |
| 0.15 | 100% | 0% | 80% |
| 0.20 | 100% | 0% | 80% |
| 0.25 | 100% | 0% | 80% |
| 0.30 | 100% | 14% | 83% |
| 0.35 | 100% | 43% | 89% |
| 0.40 | 86% | 57% | 80% |
| 0.45 | 68% | 71% | 69% |

Questions whose best match was not ranked first:

- What was Northwind's total revenue in fiscal year 2025? — rank 4; got northwind-annual-report-2025.pdf p.1 (0.53), competitor-analysis-q4.pdf p.1 (0.48), forecast-product-manual.pdf p.1 (0.50)
- Was the company profitable in 2025? — rank 4; got competitor-analysis-q4.pdf p.1 (0.48), northwind-annual-report-2025.pdf p.1 (0.46), competitor-analysis-q4.pdf p.2 (0.41)
- What revenue target did the board set for next year? — rank 3; got northwind-annual-report-2025.pdf p.2 (0.39), competitor-analysis-q4.pdf p.1 (0.38), northwind-annual-report-2025.pdf p.3 (0.34)
- How accurate are the forecasts? — rank 2; got forecast-product-manual.pdf p.1 (0.49), forecast-product-manual.pdf p.3 (0.49)

### End-to-end answers · mock `mock-1`

| Answered (answerable) | Facts correct | Grounded | Citation precision | Refused (unanswerable) | p50 | p95 | Tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 100% | 54% | 100% | 86% | 14% | 0.4s | 0.5s | 8398 |

## vector+rerank · chunk size 250 (overlap 50) · 14 chunks

| Metric | @1 | @3 | @5 | @8 |
| --- | --- | --- | --- | --- |
| Recall | 93% | 100% | 100% | 100% |
| Hit rate | 93% | 100% | 100% | 100% |
| Precision | 93% | 33% | 20% | 12% |

MRR **0.964** · retrieval latency p50 1494.0 ms, p95 1997.3 ms

Top-1 accuracy by question type: distractor 100% (n=3), lookup 93% (n=15), paraphrase 90% (n=10)

Not-found threshold sweep (top-1 cosine score):

| RAG_MIN_SCORE | answerable attempted | unanswerable refused | accuracy |
| --- | --- | --- | --- |
| 0.10 | 100% | 0% | 80% |
| 0.15 | 100% | 0% | 80% |
| 0.20 | 100% | 0% | 80% |
| 0.25 | 100% | 0% | 80% |
| 0.30 | 100% | 14% | 83% |
| 0.35 | 100% | 43% | 89% |
| 0.40 | 86% | 57% | 80% |
| 0.45 | 68% | 71% | 69% |

Questions whose best match was not ranked first:

- What was Northwind's total revenue in fiscal year 2025? — rank 2; got competitor-analysis-q4.pdf p.1 (0.48), northwind-annual-report-2025.pdf p.2 (0.40), northwind-annual-report-2025.pdf p.1 (0.53)
- Was the company profitable in 2025? — rank 2; got northwind-annual-report-2025.pdf p.1 (0.46), northwind-annual-report-2025.pdf p.2 (0.42), competitor-analysis-q4.pdf p.2 (0.41)

### End-to-end answers · mock `mock-1`

| Answered (answerable) | Facts correct | Grounded | Citation precision | Refused (unanswerable) | p50 | p95 | Tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 100% | 61% | 100% | 93% | 14% | 0.5s | 1.2s | 8404 |

## hybrid+rerank · chunk size 250 (overlap 50) · 14 chunks

| Metric | @1 | @3 | @5 | @8 |
| --- | --- | --- | --- | --- |
| Recall | 93% | 100% | 100% | 100% |
| Hit rate | 93% | 100% | 100% | 100% |
| Precision | 93% | 33% | 20% | 12% |

MRR **0.964** · retrieval latency p50 1654.0 ms, p95 2349.6 ms

Top-1 accuracy by question type: distractor 100% (n=3), lookup 93% (n=15), paraphrase 90% (n=10)

Not-found threshold sweep (top-1 cosine score):

| RAG_MIN_SCORE | answerable attempted | unanswerable refused | accuracy |
| --- | --- | --- | --- |
| 0.10 | 100% | 0% | 80% |
| 0.15 | 100% | 0% | 80% |
| 0.20 | 100% | 0% | 80% |
| 0.25 | 100% | 0% | 80% |
| 0.30 | 100% | 14% | 83% |
| 0.35 | 100% | 43% | 89% |
| 0.40 | 86% | 57% | 80% |
| 0.45 | 68% | 71% | 69% |

Questions whose best match was not ranked first:

- What was Northwind's total revenue in fiscal year 2025? — rank 2; got competitor-analysis-q4.pdf p.1 (0.48), northwind-annual-report-2025.pdf p.2 (0.40), northwind-annual-report-2025.pdf p.1 (0.53)
- Was the company profitable in 2025? — rank 2; got northwind-annual-report-2025.pdf p.1 (0.46), northwind-annual-report-2025.pdf p.2 (0.42), competitor-analysis-q4.pdf p.2 (0.41)

### End-to-end answers · mock `mock-1`

| Answered (answerable) | Facts correct | Grounded | Citation precision | Refused (unanswerable) | p50 | p95 | Tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 100% | 61% | 100% | 93% | 14% | 0.9s | 1.4s | 8404 |
