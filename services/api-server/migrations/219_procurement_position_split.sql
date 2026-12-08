BEGIN;
-- Исходная позиция остаётся для истории и старых предложений, но не открывается повторно.
ALTER TABLE mydb.procurement_positions ADD COLUMN replaced_at timestamptz;
COMMIT;
