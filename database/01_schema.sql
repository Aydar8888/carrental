CREATE TABLE branches (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name VARCHAR(100) NOT NULL UNIQUE,
    address VARCHAR(255) NOT NULL,
    phone VARCHAR(20) NOT NULL
);

CREATE TABLE car_categories (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name VARCHAR(50) NOT NULL UNIQUE,
    daily_price NUMERIC(10, 2) NOT NULL CHECK (daily_price > 0 AND daily_price <> 'NaN')
);

CREATE TABLE customers (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    full_name VARCHAR(150) NOT NULL,
    phone VARCHAR(20) NOT NULL UNIQUE,
    email VARCHAR(255) UNIQUE
);

CREATE TABLE services (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name VARCHAR(100) NOT NULL UNIQUE,
    price NUMERIC(10, 2) NOT NULL CHECK (price > 0 AND price <> 'NaN')
);

CREATE TABLE employees (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    branch_id INTEGER NOT NULL REFERENCES branches (id),
    full_name VARCHAR(150) NOT NULL,
    phone VARCHAR(20) NOT NULL,
    position VARCHAR(100) NOT NULL
);

CREATE TABLE cars (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    branch_id INTEGER NOT NULL REFERENCES branches (id),
    category_id INTEGER NOT NULL REFERENCES car_categories (id),
    brand VARCHAR(50) NOT NULL,
    model VARCHAR(100) NOT NULL,
    plate_number VARCHAR(20) NOT NULL UNIQUE,
    production_year INTEGER NOT NULL CHECK (production_year BETWEEN 1886 AND 9999),
    mileage INTEGER NOT NULL CHECK (mileage >= 0)
);

CREATE TABLE driver_licenses (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id INTEGER NOT NULL UNIQUE REFERENCES customers (id),
    license_number VARCHAR(30) NOT NULL UNIQUE,
    issue_date DATE NOT NULL,
    expiry_date DATE NOT NULL,
    CHECK (expiry_date > issue_date)
);

CREATE TABLE maintenance (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    car_id INTEGER NOT NULL REFERENCES cars (id),
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    description TEXT NOT NULL,
    cost NUMERIC(10, 2) NOT NULL CHECK (cost >= 0 AND cost <> 'NaN'),
    CHECK (end_date > start_date)
);

CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TABLE bookings (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers (id),
    car_id INTEGER NOT NULL REFERENCES cars (id),
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    agreed_daily_price NUMERIC(10, 2) NOT NULL
        CHECK (agreed_daily_price > 0 AND agreed_daily_price <> 'NaN'),
    status VARCHAR(20) NOT NULL DEFAULT 'confirmed'
        CHECK (status IN ('confirmed', 'cancelled', 'fulfilled')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (end_date > start_date),

    CONSTRAINT no_overlapping_bookings EXCLUDE USING gist (
        car_id WITH =,
        daterange(start_date, end_date, '[)') WITH &&
    ) WHERE (status <> 'cancelled')
);

CREATE TABLE booking_services (
    booking_id INTEGER NOT NULL REFERENCES bookings (id) ON DELETE CASCADE,
    service_id INTEGER NOT NULL REFERENCES services (id),
    agreed_price NUMERIC(10, 2) NOT NULL CHECK (agreed_price > 0 AND agreed_price <> 'NaN'),
    PRIMARY KEY (booking_id, service_id)
);

CREATE TABLE rentals (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    booking_id INTEGER NOT NULL UNIQUE REFERENCES bookings (id),
    issued_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    returned_at TIMESTAMPTZ,
    late_fee NUMERIC(10, 2) NOT NULL DEFAULT 0 CHECK (late_fee >= 0 AND late_fee <> 'NaN'),
    CHECK (returned_at IS NULL OR returned_at >= issued_at),
    CHECK (returned_at IS NOT NULL OR late_fee = 0)
);

CREATE TABLE inspections (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    rental_id INTEGER NOT NULL REFERENCES rentals (id),
    employee_id INTEGER NOT NULL REFERENCES employees (id),
    inspection_type VARCHAR(10) NOT NULL CHECK (inspection_type IN ('pickup', 'return')),
    inspected_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    mileage INTEGER NOT NULL CHECK (mileage >= 0),
    description TEXT,
    damage_fee NUMERIC(10, 2) NOT NULL DEFAULT 0 CHECK (damage_fee >= 0 AND damage_fee <> 'NaN'),
    UNIQUE (rental_id, inspection_type),
    CHECK (inspection_type = 'return' OR damage_fee = 0)
);

CREATE TABLE payments (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    rental_id INTEGER NOT NULL UNIQUE REFERENCES rentals (id),
    amount NUMERIC(10, 2) NOT NULL CHECK (amount > 0 AND amount <> 'NaN'),
    payment_method VARCHAR(20) NOT NULL CHECK (payment_method IN ('cash', 'card')),
    paid_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
