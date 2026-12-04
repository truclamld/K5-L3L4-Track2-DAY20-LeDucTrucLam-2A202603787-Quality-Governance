-- Q01
SELECT e.unit_id FROM scope e
LEFT JOIN ledger l USING (order_id, source_seq)
-- DONE CP1: select failures against the payment ledger, including missing matches.
WHERE l.order_id IS NULL
   OR e.amount_vnd IS DISTINCT FROM l.amount_vnd;


-- Q02
SELECT e.unit_id FROM scope e
LEFT JOIN status_snapshot s USING (order_id, cutoff_utc)
-- DONE CP1: select failures against the snapshot at the same cutoff.
WHERE s.order_id IS NULL
   OR e.status IS DISTINCT FROM s.status;


-- Q03
SELECT unit_id FROM scope
-- DONE CP1: identify missing or blank customer identifiers.
WHERE customer_id IS NULL
   OR regexp_full_match(customer_id, '[[:space:]]*');


-- Q04
SELECT unit_id FROM scope
-- DONE CP1: check the original amount type and the business value domains.
WHERE amount_is_integer IS NOT TRUE
   OR amount_vnd IS NULL
   OR amount_vnd < 0
   OR status IS NULL
   OR status NOT IN ('pending', 'paid', 'cancelled', 'refunded');


-- Q05
SELECT unit_id FROM scope
GROUP BY order_id, source_seq, unit_id
-- DONE CP1: identify duplicate source keys.
HAVING COUNT(source_seq) > 1;


-- Q06
SELECT unit_id FROM scope
-- DONE CP1: check elapsed time between event and receipt.
WHERE (ingest_ts - event_at) NOT BETWEEN INTERVAL '0 seconds' AND INTERVAL '300 seconds';
