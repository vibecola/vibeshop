ALTER TABLE mydb.procurement_offer_items
    DROP CONSTRAINT procurement_offer_items_discount_range,
    ADD CONSTRAINT procurement_offer_items_discount_range CHECK (
        discount_value >= 1 AND (discount_kind <> 'percent' OR discount_value <= 100)
    );
