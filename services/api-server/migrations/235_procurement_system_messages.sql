ALTER TABLE mydb.procurement_request_messages
    DROP CONSTRAINT procurement_request_messages_sender_role_check,
    ADD CONSTRAINT procurement_request_messages_sender_role_check CHECK (
        sender_role IN ('designer', 'company', 'system')
    );
