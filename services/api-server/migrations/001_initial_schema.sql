-- Initial schema: baseline state before incremental migrations (001–007 were applied manually).
-- On existing servers insert this version into schema_migrations WITHOUT running the SQL:
--   INSERT INTO mydb.schema_migrations (version) VALUES ('001_initial_schema.sql') ON CONFLICT DO NOTHING;
-- On fresh servers run this file first, then apply 008+ in order.

CREATE SCHEMA IF NOT EXISTS mydb;

-- ============================================================
-- FUNCTIONS
-- ============================================================

CREATE OR REPLACE FUNCTION mydb.prevent_hard_delete_company() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM mydb.productgroup
        WHERE company_id = OLD.id
        AND deleted_at IS NULL
    ) THEN
        RAISE EXCEPTION 'Нельзя удалить компанию "%" - есть активные товары. Сначала удалите или переместите товары.', OLD.name;
    END IF;
    RAISE WARNING 'Рекомендуется использовать мягкое удаление: UPDATE mydb.companies SET deleted_at = NOW() WHERE id = %', OLD.id;
    RETURN OLD;
END;
$$;

CREATE OR REPLACE FUNCTION mydb.prevent_hard_delete_user() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM mydb.companies
        WHERE user_id = OLD.id
        AND deleted_at IS NULL
    ) THEN
        RAISE EXCEPTION 'Нельзя удалить пользователя "%" - есть активные компании. Сначала удалите или передайте компании.', OLD.username;
    END IF;
    RAISE WARNING 'Рекомендуется использовать мягкое удаление: UPDATE mydb.users SET deleted_at = NOW() WHERE id = %', OLD.id;
    RETURN OLD;
END;
$$;

CREATE OR REPLACE FUNCTION mydb.restore_company(p_company_id integer) RETURNS boolean
    LANGUAGE plpgsql AS $$
BEGIN
    UPDATE mydb.companies
    SET deleted_at = NULL, is_active = true, updated_at = NOW()
    WHERE id = p_company_id;
    RETURN FOUND;
END;
$$;

CREATE OR REPLACE FUNCTION mydb.restore_product(p_product_id integer) RETURNS boolean
    LANGUAGE plpgsql AS $$
BEGIN
    UPDATE mydb.products
    SET deleted_at = NULL, is_active = true, updated_at = NOW()
    WHERE id = p_product_id AND deleted_at IS NOT NULL;
    RETURN FOUND;
END;
$$;

CREATE OR REPLACE FUNCTION mydb.restore_user(p_user_id integer) RETURNS boolean
    LANGUAGE plpgsql AS $$
BEGIN
    UPDATE mydb.users
    SET deleted_at = NULL, is_active = true, updated_at = NOW()
    WHERE id = p_user_id;
    RETURN FOUND;
END;
$$;

CREATE OR REPLACE FUNCTION mydb.soft_delete_company(p_company_id integer) RETURNS boolean
    LANGUAGE plpgsql AS $$
BEGIN
    UPDATE mydb.companies
    SET deleted_at = NOW(), is_active = false, updated_at = NOW()
    WHERE id = p_company_id AND deleted_at IS NULL;
    RETURN FOUND;
END;
$$;

CREATE OR REPLACE FUNCTION mydb.soft_delete_product(p_product_id integer) RETURNS boolean
    LANGUAGE plpgsql AS $$
BEGIN
    UPDATE mydb.products
    SET deleted_at = NOW(), is_active = false, updated_at = NOW()
    WHERE id = p_product_id AND deleted_at IS NULL;
    RETURN FOUND;
END;
$$;

CREATE OR REPLACE FUNCTION mydb.soft_delete_user(p_user_id integer) RETURNS boolean
    LANGUAGE plpgsql AS $$
BEGIN
    UPDATE mydb.users
    SET deleted_at = NOW(), is_active = false, updated_at = NOW()
    WHERE id = p_user_id;
    RETURN FOUND;
END;
$$;

CREATE OR REPLACE FUNCTION mydb.update_product_variant_search_attributes() RETURNS trigger
    LANGUAGE plpgsql AS $$
DECLARE
    target_variant_id INTEGER;
    new_search_attributes JSONB;
BEGIN
    IF (TG_OP = 'DELETE') THEN
        target_variant_id := OLD.variant_id;
    ELSE
        target_variant_id := NEW.variant_id;
    END IF;

    WITH attrs AS (
        SELECT
            a.name AS attr_name,
            MAX(av.display_value) AS attr_value
        FROM mydb.product_attributes pa
        JOIN mydb.attribute_values av ON pa.attribute_value_id = av.id
        JOIN mydb.attributes a ON av.attribute_id = a.id
        WHERE pa.variant_id = target_variant_id
        GROUP BY a.name
    )
    SELECT COALESCE(jsonb_object_agg(attr_name, attr_value), '{}'::jsonb)
    INTO new_search_attributes
    FROM attrs;

    UPDATE mydb.products
    SET search_attributes = new_search_attributes
    WHERE id = target_variant_id;

    RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION mydb.update_specialists_updated_at() RETURNS trigger
    LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at = CURRENT_TIMESTAMP;
    RETURN NEW;
END;
$$;

-- ============================================================
-- TABLES
-- ============================================================

CREATE TABLE mydb.users (
    id integer NOT NULL,
    username character varying(45) NOT NULL,
    password_hash text NOT NULL,
    user_type character varying(20) NOT NULL,
    is_active boolean DEFAULT true,
    is_verified boolean DEFAULT false,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    deleted_at timestamp with time zone,
    CONSTRAINT users_user_type_check CHECK (((user_type)::text = ANY (ARRAY[('company'::character varying)::text, ('specialist'::character varying)::text, ('admin'::character varying)::text])))
);

CREATE SEQUENCE mydb.users_id_seq AS integer START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;
ALTER SEQUENCE mydb.users_id_seq OWNED BY mydb.users.id;
ALTER TABLE ONLY mydb.users ALTER COLUMN id SET DEFAULT nextval('mydb.users_id_seq'::regclass);

CREATE TABLE mydb.companies (
    id integer NOT NULL,
    name character varying(255) NOT NULL,
    description text,
    logo character varying(1024),
    logo_thumbnail character varying(1024),
    user_id integer NOT NULL,
    is_active boolean DEFAULT false NOT NULL,
    deleted_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    url character varying(255),
    phone_number character varying(20),
    is_nationwide boolean DEFAULT false NOT NULL,
    logo_file_id character varying(36) DEFAULT NULL::character varying,
    is_verified boolean DEFAULT false NOT NULL
);

CREATE SEQUENCE mydb.companies_id_seq AS integer START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;
ALTER SEQUENCE mydb.companies_id_seq OWNED BY mydb.companies.id;
ALTER TABLE ONLY mydb.companies ALTER COLUMN id SET DEFAULT nextval('mydb.companies_id_seq'::regclass);

CREATE TABLE mydb.cities (
    id integer NOT NULL,
    name character varying(100) NOT NULL
);

CREATE SEQUENCE mydb.cities_id_seq AS integer START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;
ALTER SEQUENCE mydb.cities_id_seq OWNED BY mydb.cities.id;
ALTER TABLE ONLY mydb.cities ALTER COLUMN id SET DEFAULT nextval('mydb.cities_id_seq'::regclass);

CREATE TABLE mydb.city_company (
    city_id integer NOT NULL,
    company_id integer NOT NULL
);

CREATE TABLE mydb.categories (
    id integer NOT NULL,
    name character varying(255) NOT NULL,
    slug character varying(255) NOT NULL,
    parent_id integer,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    image_url text NOT NULL,
    sort_order integer DEFAULT 0 NOT NULL
);

CREATE SEQUENCE mydb.categories_id_seq AS integer START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;
ALTER SEQUENCE mydb.categories_id_seq OWNED BY mydb.categories.id;
ALTER TABLE ONLY mydb.categories ALTER COLUMN id SET DEFAULT nextval('mydb.categories_id_seq'::regclass);

CREATE TABLE mydb.attributes (
    id integer NOT NULL,
    name character varying(100) NOT NULL,
    value_type character varying(20) NOT NULL,
    unit character varying(20),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    is_filterable boolean DEFAULT false,
    filter_type character varying(50) DEFAULT 'checkbox'::character varying,
    CONSTRAINT attributes_value_type_check CHECK (((value_type)::text = ANY (ARRAY[('color'::character varying)::text, ('enum'::character varying)::text, ('number'::character varying)::text, ('text'::character varying)::text])))
);

CREATE SEQUENCE mydb.attributes_id_seq AS integer START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;
ALTER SEQUENCE mydb.attributes_id_seq OWNED BY mydb.attributes.id;
ALTER TABLE ONLY mydb.attributes ALTER COLUMN id SET DEFAULT nextval('mydb.attributes_id_seq'::regclass);

CREATE TABLE mydb.attribute_values (
    id integer NOT NULL,
    attribute_id integer NOT NULL,
    display_value character varying(255) NOT NULL,
    color_hex character varying(7),
    numeric_value numeric(10,2),
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    sort_order integer DEFAULT 0
);

CREATE SEQUENCE mydb.attribute_values_id_seq AS integer START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;
ALTER SEQUENCE mydb.attribute_values_id_seq OWNED BY mydb.attribute_values.id;
ALTER TABLE ONLY mydb.attribute_values ALTER COLUMN id SET DEFAULT nextval('mydb.attribute_values_id_seq'::regclass);

CREATE TABLE mydb.category_attributes (
    category_id integer NOT NULL,
    attribute_id integer NOT NULL,
    created_at timestamp without time zone DEFAULT now(),
    sort_order integer DEFAULT 0
);

CREATE TABLE mydb.productgroup (
    id integer NOT NULL,
    category_id integer,
    is_active boolean DEFAULT true,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    company_id integer NOT NULL,
    deleted_at timestamp with time zone
);

CREATE SEQUENCE mydb.products_id_seq AS integer START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;
ALTER SEQUENCE mydb.products_id_seq OWNED BY mydb.productgroup.id;
ALTER TABLE ONLY mydb.productgroup ALTER COLUMN id SET DEFAULT nextval('mydb.products_id_seq'::regclass);

CREATE TABLE mydb.products (
    id integer NOT NULL,
    product_id integer NOT NULL,
    sku character varying(100) NOT NULL,
    price numeric(10,2) DEFAULT 0.00,
    is_active boolean DEFAULT true,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    search_attributes jsonb DEFAULT '{}'::jsonb,
    description text,
    discount_percent integer,
    old_price numeric(10,2),
    name character varying(255) NOT NULL,
    external_id character varying(255),
    is_custom boolean DEFAULT false NOT NULL,
    unit character varying(20) DEFAULT 'шт'::character varying NOT NULL,
    quantity numeric(12,3)
);

CREATE SEQUENCE mydb.product_variants_id_seq AS integer START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;
ALTER SEQUENCE mydb.product_variants_id_seq OWNED BY mydb.products.id;
ALTER TABLE ONLY mydb.products ALTER COLUMN id SET DEFAULT nextval('mydb.product_variants_id_seq'::regclass);

CREATE TABLE mydb.product_attributes (
    variant_id integer NOT NULL,
    attribute_value_id integer NOT NULL,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    is_variation boolean DEFAULT false NOT NULL
);

CREATE TABLE mydb.product_images (
    id integer NOT NULL,
    variant_id integer NOT NULL,
    image_url character varying(500) NOT NULL,
    alt_text character varying(255),
    is_primary boolean DEFAULT false,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    sort_order integer DEFAULT 0,
    thumbnail_url character varying(36) DEFAULT NULL::character varying
);

CREATE SEQUENCE mydb.product_images_id_seq AS integer START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;
ALTER SEQUENCE mydb.product_images_id_seq OWNED BY mydb.product_images.id;
ALTER TABLE ONLY mydb.product_images ALTER COLUMN id SET DEFAULT nextval('mydb.product_images_id_seq'::regclass);

CREATE TABLE mydb.rooms (
    id integer NOT NULL,
    name character varying(100) NOT NULL,
    image_url text,
    sort_order integer DEFAULT 0 NOT NULL
);

CREATE SEQUENCE mydb.rooms_id_seq AS integer START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;
ALTER SEQUENCE mydb.rooms_id_seq OWNED BY mydb.rooms.id;
ALTER TABLE ONLY mydb.rooms ALTER COLUMN id SET DEFAULT nextval('mydb.rooms_id_seq'::regclass);

CREATE TABLE mydb.room_categories (
    room_id integer NOT NULL,
    category_id integer NOT NULL
);

CREATE TABLE mydb.specialists (
    id integer NOT NULL,
    user_id integer,
    company_id integer,
    role character varying(20) NOT NULL,
    full_name character varying(255) NOT NULL,
    about text,
    experience_years smallint DEFAULT 0 NOT NULL,
    phone_number character varying(20),
    email character varying(255),
    is_active boolean DEFAULT true NOT NULL,
    is_verified boolean DEFAULT false NOT NULL,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    deleted_at timestamp with time zone,
    avatar character varying(1024),
    avatar_thumbnail character varying(1024),
    is_nationwide boolean DEFAULT false NOT NULL,
    CONSTRAINT specialists_experience_years_check CHECK ((experience_years >= 0)),
    CONSTRAINT specialists_role_check CHECK (((role)::text = ANY (ARRAY[('designer'::character varying)::text, ('expert'::character varying)::text])))
);

CREATE SEQUENCE mydb.specialists_id_seq AS integer START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;
ALTER SEQUENCE mydb.specialists_id_seq OWNED BY mydb.specialists.id;
ALTER TABLE ONLY mydb.specialists ALTER COLUMN id SET DEFAULT nextval('mydb.specialists_id_seq'::regclass);

CREATE TABLE mydb.city_specialist (
    city_id integer NOT NULL,
    specialist_id integer NOT NULL
);

CREATE TABLE mydb.specializations (
    id integer NOT NULL,
    name character varying(255) NOT NULL,
    role character varying(20) NOT NULL,
    description text,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT specializations_role_check CHECK (((role)::text = ANY (ARRAY[('designer'::character varying)::text, ('expert'::character varying)::text])))
);

CREATE SEQUENCE mydb.specializations_id_seq AS integer START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;
ALTER SEQUENCE mydb.specializations_id_seq OWNED BY mydb.specializations.id;
ALTER TABLE ONLY mydb.specializations ALTER COLUMN id SET DEFAULT nextval('mydb.specializations_id_seq'::regclass);

CREATE TABLE mydb.specialist_specializations (
    specialist_id integer NOT NULL,
    specialization_id integer NOT NULL
);

CREATE TABLE mydb.specialist_contacts (
    id integer NOT NULL,
    specialist_id integer NOT NULL,
    name character varying(100) NOT NULL,
    value character varying(255) NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE SEQUENCE mydb.specialist_contacts_id_seq AS integer START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;
ALTER SEQUENCE mydb.specialist_contacts_id_seq OWNED BY mydb.specialist_contacts.id;
ALTER TABLE ONLY mydb.specialist_contacts ALTER COLUMN id SET DEFAULT nextval('mydb.specialist_contacts_id_seq'::regclass);

CREATE TABLE mydb.interior_attribute_types (
    id integer NOT NULL,
    name character varying(255) NOT NULL,
    sort_order integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);

CREATE SEQUENCE mydb.interior_attribute_types_id_seq AS integer START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;
ALTER SEQUENCE mydb.interior_attribute_types_id_seq OWNED BY mydb.interior_attribute_types.id;
ALTER TABLE ONLY mydb.interior_attribute_types ALTER COLUMN id SET DEFAULT nextval('mydb.interior_attribute_types_id_seq'::regclass);

CREATE TABLE mydb.interiors (
    id integer NOT NULL,
    name character varying(255) NOT NULL,
    description text,
    type character varying(30) NOT NULL,
    specialist_id integer,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    deleted_at timestamp with time zone,
    is_active boolean DEFAULT false NOT NULL,
    is_published boolean DEFAULT false NOT NULL,
    CONSTRAINT interiors_type_check CHECK (((type)::text = ANY (ARRAY[('design_project'::character varying)::text, ('architectural_solution'::character varying)::text])))
);

CREATE SEQUENCE mydb.interiors_id_seq AS integer START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;
ALTER SEQUENCE mydb.interiors_id_seq OWNED BY mydb.interiors.id;
ALTER TABLE ONLY mydb.interiors ALTER COLUMN id SET DEFAULT nextval('mydb.interiors_id_seq'::regclass);

CREATE TABLE mydb.interior_attributes (
    interior_id integer NOT NULL,
    interior_attribute_type_id integer NOT NULL,
    value text NOT NULL
);

CREATE TABLE mydb.interior_images (
    id integer NOT NULL,
    interior_id integer NOT NULL,
    image_url text NOT NULL,
    thumbnail_url text NOT NULL,
    sort_order integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE SEQUENCE mydb.interior_images_id_seq AS integer START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;
ALTER SEQUENCE mydb.interior_images_id_seq OWNED BY mydb.interior_images.id;
ALTER TABLE ONLY mydb.interior_images ALTER COLUMN id SET DEFAULT nextval('mydb.interior_images_id_seq'::regclass);

CREATE TABLE mydb.interior_products (
    interior_id integer NOT NULL,
    product_id integer NOT NULL,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS mydb.schema_migrations (
    version text PRIMARY KEY,
    applied_at timestamp with time zone DEFAULT now() NOT NULL
);

-- ============================================================
-- PRIMARY KEYS
-- ============================================================

ALTER TABLE ONLY mydb.users ADD CONSTRAINT users_pkey PRIMARY KEY (id);
ALTER TABLE ONLY mydb.companies ADD CONSTRAINT companies_pkey PRIMARY KEY (id);
ALTER TABLE ONLY mydb.cities ADD CONSTRAINT cities_pkey PRIMARY KEY (id);
ALTER TABLE ONLY mydb.city_company ADD CONSTRAINT city_company_pkey PRIMARY KEY (city_id, company_id);
ALTER TABLE ONLY mydb.categories ADD CONSTRAINT categories_pkey PRIMARY KEY (id);
ALTER TABLE ONLY mydb.attributes ADD CONSTRAINT attributes_pkey PRIMARY KEY (id);
ALTER TABLE ONLY mydb.attribute_values ADD CONSTRAINT attribute_values_pkey PRIMARY KEY (id);
ALTER TABLE ONLY mydb.category_attributes ADD CONSTRAINT category_attributes_pkey PRIMARY KEY (category_id, attribute_id);
ALTER TABLE ONLY mydb.productgroup ADD CONSTRAINT products_pkey PRIMARY KEY (id);
ALTER TABLE ONLY mydb.products ADD CONSTRAINT product_variants_pkey PRIMARY KEY (id);
ALTER TABLE ONLY mydb.product_attributes ADD CONSTRAINT variant_attributes_pkey PRIMARY KEY (variant_id, attribute_value_id);
ALTER TABLE ONLY mydb.product_images ADD CONSTRAINT product_images_pkey PRIMARY KEY (id);
ALTER TABLE ONLY mydb.rooms ADD CONSTRAINT rooms_pkey PRIMARY KEY (id);
ALTER TABLE ONLY mydb.room_categories ADD CONSTRAINT room_categories_pkey PRIMARY KEY (room_id, category_id);
ALTER TABLE ONLY mydb.specialists ADD CONSTRAINT specialists_pkey PRIMARY KEY (id);
ALTER TABLE ONLY mydb.city_specialist ADD CONSTRAINT city_specialist_pkey PRIMARY KEY (city_id, specialist_id);
ALTER TABLE ONLY mydb.specializations ADD CONSTRAINT specializations_pkey PRIMARY KEY (id);
ALTER TABLE ONLY mydb.specialist_specializations ADD CONSTRAINT specialist_specializations_pkey PRIMARY KEY (specialist_id, specialization_id);
ALTER TABLE ONLY mydb.specialist_contacts ADD CONSTRAINT specialist_contacts_pkey PRIMARY KEY (id);
ALTER TABLE ONLY mydb.interior_attribute_types ADD CONSTRAINT interior_attribute_types_pkey PRIMARY KEY (id);
ALTER TABLE ONLY mydb.interiors ADD CONSTRAINT interiors_pkey PRIMARY KEY (id);
ALTER TABLE ONLY mydb.interior_attributes ADD CONSTRAINT interior_attributes_pkey PRIMARY KEY (interior_id, interior_attribute_type_id);
ALTER TABLE ONLY mydb.interior_images ADD CONSTRAINT interior_images_pkey PRIMARY KEY (id);
ALTER TABLE ONLY mydb.interior_products ADD CONSTRAINT interior_products_pkey PRIMARY KEY (interior_id, product_id);
-- schema_migrations PK defined inline in CREATE TABLE above

-- ============================================================
-- UNIQUE CONSTRAINTS
-- ============================================================

ALTER TABLE ONLY mydb.users ADD CONSTRAINT users_username_key UNIQUE (username);
ALTER TABLE ONLY mydb.categories ADD CONSTRAINT categories_slug_key UNIQUE (slug);
ALTER TABLE ONLY mydb.categories ADD CONSTRAINT unique_category_name UNIQUE (name);
ALTER TABLE ONLY mydb.attribute_values ADD CONSTRAINT attribute_values_attribute_id_display_value_key UNIQUE (attribute_id, display_value);
ALTER TABLE ONLY mydb.products ADD CONSTRAINT product_variants_sku_key UNIQUE (sku);
ALTER TABLE ONLY mydb.products ADD CONSTRAINT products_external_id_key UNIQUE (external_id);
ALTER TABLE ONLY mydb.interior_attribute_types ADD CONSTRAINT interior_attribute_types_name_key UNIQUE (name);

-- ============================================================
-- FOREIGN KEYS
-- ============================================================

ALTER TABLE ONLY mydb.companies ADD CONSTRAINT companies_user_id_fkey FOREIGN KEY (user_id) REFERENCES mydb.users(id) ON UPDATE CASCADE ON DELETE RESTRICT;
ALTER TABLE ONLY mydb.city_company ADD CONSTRAINT city_company_city_id_fkey FOREIGN KEY (city_id) REFERENCES mydb.cities(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.city_company ADD CONSTRAINT city_company_company_id_fkey FOREIGN KEY (company_id) REFERENCES mydb.companies(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.categories ADD CONSTRAINT categories_parent_id_fkey FOREIGN KEY (parent_id) REFERENCES mydb.categories(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.attribute_values ADD CONSTRAINT attribute_values_attribute_id_fkey FOREIGN KEY (attribute_id) REFERENCES mydb.attributes(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.category_attributes ADD CONSTRAINT fk_category FOREIGN KEY (category_id) REFERENCES mydb.categories(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.category_attributes ADD CONSTRAINT fk_attribute FOREIGN KEY (attribute_id) REFERENCES mydb.attributes(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.productgroup ADD CONSTRAINT products_company_id_fkey FOREIGN KEY (company_id) REFERENCES mydb.companies(id) ON UPDATE CASCADE ON DELETE RESTRICT;
ALTER TABLE ONLY mydb.productgroup ADD CONSTRAINT products_category_id_fkey FOREIGN KEY (category_id) REFERENCES mydb.categories(id) ON UPDATE CASCADE ON DELETE SET NULL;
ALTER TABLE ONLY mydb.products ADD CONSTRAINT product_variants_product_id_fkey FOREIGN KEY (product_id) REFERENCES mydb.productgroup(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.product_attributes ADD CONSTRAINT variant_attributes_variant_id_fkey FOREIGN KEY (variant_id) REFERENCES mydb.products(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.product_attributes ADD CONSTRAINT variant_attributes_attribute_value_id_fkey FOREIGN KEY (attribute_value_id) REFERENCES mydb.attribute_values(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.product_images ADD CONSTRAINT product_images_variant_id_fkey FOREIGN KEY (variant_id) REFERENCES mydb.products(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.room_categories ADD CONSTRAINT room_categories_room_id_fkey FOREIGN KEY (room_id) REFERENCES mydb.rooms(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.room_categories ADD CONSTRAINT room_categories_category_id_fkey FOREIGN KEY (category_id) REFERENCES mydb.categories(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.specialists ADD CONSTRAINT specialists_user_id_fkey FOREIGN KEY (user_id) REFERENCES mydb.users(id) ON DELETE SET NULL;
ALTER TABLE ONLY mydb.specialists ADD CONSTRAINT specialists_company_id_fkey FOREIGN KEY (company_id) REFERENCES mydb.companies(id) ON DELETE SET NULL;
ALTER TABLE ONLY mydb.city_specialist ADD CONSTRAINT city_specialist_city_id_fkey FOREIGN KEY (city_id) REFERENCES mydb.cities(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.city_specialist ADD CONSTRAINT city_specialist_specialist_id_fkey FOREIGN KEY (specialist_id) REFERENCES mydb.specialists(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.specialist_specializations ADD CONSTRAINT specialist_specializations_specialist_id_fkey FOREIGN KEY (specialist_id) REFERENCES mydb.specialists(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.specialist_specializations ADD CONSTRAINT specialist_specializations_specialization_id_fkey FOREIGN KEY (specialization_id) REFERENCES mydb.specializations(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.specialist_contacts ADD CONSTRAINT specialist_contacts_specialist_id_fkey FOREIGN KEY (specialist_id) REFERENCES mydb.specialists(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.interiors ADD CONSTRAINT interiors_specialist_id_fkey FOREIGN KEY (specialist_id) REFERENCES mydb.specialists(id) ON DELETE SET NULL;
ALTER TABLE ONLY mydb.interior_attributes ADD CONSTRAINT interior_attributes_interior_id_fkey FOREIGN KEY (interior_id) REFERENCES mydb.interiors(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.interior_attributes ADD CONSTRAINT interior_attributes_interior_attribute_type_id_fkey FOREIGN KEY (interior_attribute_type_id) REFERENCES mydb.interior_attribute_types(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.interior_images ADD CONSTRAINT interior_images_interior_id_fkey FOREIGN KEY (interior_id) REFERENCES mydb.interiors(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.interior_products ADD CONSTRAINT interior_products_interior_id_fkey FOREIGN KEY (interior_id) REFERENCES mydb.interiors(id) ON DELETE CASCADE;
ALTER TABLE ONLY mydb.interior_products ADD CONSTRAINT interior_products_product_id_fkey FOREIGN KEY (product_id) REFERENCES mydb.products(id) ON DELETE CASCADE;

-- ============================================================
-- INDEXES
-- ============================================================

CREATE INDEX idx_users_username ON mydb.users USING btree (username);
CREATE INDEX idx_users_type ON mydb.users USING btree (user_type);
CREATE INDEX idx_users_deleted_at ON mydb.users USING btree (deleted_at) WHERE (deleted_at IS NULL);
CREATE INDEX idx_companies_active ON mydb.companies USING btree (user_id) WHERE (is_active = true);
CREATE INDEX idx_categories_parent ON mydb.categories USING btree (parent_id);
CREATE INDEX idx_attributes_type ON mydb.attributes USING btree (value_type);
CREATE INDEX idx_attribute_values_attribute ON mydb.attribute_values USING btree (attribute_id);
CREATE INDEX idx_attribute_values_numeric ON mydb.attribute_values USING btree (numeric_value) WHERE (numeric_value IS NOT NULL);
CREATE INDEX idx_attribute_values_sort ON mydb.attribute_values USING btree (attribute_id, sort_order);
CREATE INDEX idx_products_company ON mydb.productgroup USING btree (company_id) WITH (fillfactor='100', deduplicate_items='true');
CREATE INDEX idx_products_category ON mydb.productgroup USING btree (category_id);
CREATE INDEX idx_products_active ON mydb.productgroup USING btree (is_active);
CREATE INDEX idx_products_deleted_at ON mydb.productgroup USING btree (deleted_at) WHERE (deleted_at IS NULL);
CREATE INDEX idx_productgroup_company_active ON mydb.productgroup USING btree (company_id, is_active) WHERE (deleted_at IS NULL);
CREATE INDEX idx_product_variants_product ON mydb.products USING btree (product_id);
CREATE INDEX idx_product_variants_sku ON mydb.products USING btree (sku);
CREATE INDEX idx_product_variants_active ON mydb.products USING btree (is_active);
CREATE INDEX idx_product_variants_search_attributes ON mydb.products USING gin (search_attributes);
CREATE INDEX idx_variant_attributes_variant ON mydb.product_attributes USING btree (variant_id);
CREATE INDEX idx_variant_attributes_value ON mydb.product_attributes USING btree (attribute_value_id);
CREATE INDEX idx_product_images_variant ON mydb.product_images USING btree (variant_id);
CREATE INDEX idx_product_images_primary ON mydb.product_images USING btree (is_primary);
CREATE INDEX idx_product_images_sort ON mydb.product_images USING btree (variant_id, sort_order);
CREATE INDEX idx_specialists_is_nationwide ON mydb.specialists USING btree (is_nationwide);
CREATE INDEX idx_spec_specializations_sp_id ON mydb.specialist_specializations USING btree (specialization_id);
CREATE INDEX idx_specialist_contacts_specialist_id ON mydb.specialist_contacts USING btree (specialist_id);
CREATE INDEX idx_interior_images_interior_id_sort ON mydb.interior_images USING btree (interior_id, sort_order, id);
CREATE INDEX idx_interior_products_product_id ON mydb.interior_products USING btree (product_id);

-- ============================================================
-- TRIGGERS
-- ============================================================

CREATE TRIGGER tr_prevent_hard_delete_company BEFORE DELETE ON mydb.companies FOR EACH ROW EXECUTE FUNCTION mydb.prevent_hard_delete_company();
CREATE TRIGGER tr_prevent_hard_delete_user BEFORE DELETE ON mydb.users FOR EACH ROW EXECUTE FUNCTION mydb.prevent_hard_delete_user();
CREATE TRIGGER trg_product_attributes_update AFTER INSERT OR DELETE OR UPDATE ON mydb.product_attributes FOR EACH ROW EXECUTE FUNCTION mydb.update_product_variant_search_attributes();
CREATE TRIGGER trg_specialists_updated_at BEFORE UPDATE ON mydb.specialists FOR EACH ROW EXECUTE FUNCTION mydb.update_specialists_updated_at();