CREATE TABLE public.organizations (
    id bigint PRIMARY KEY,
    name text NOT NULL
);

CREATE TABLE public.customers (
    id bigint PRIMARY KEY,
    organization_id bigint NOT NULL
        REFERENCES public.organizations(id),
    name text NOT NULL
);

CREATE TABLE public.orders (
    id bigint PRIMARY KEY,
    organization_id bigint NOT NULL
        REFERENCES public.organizations(id),
    customer_id bigint NOT NULL
        REFERENCES public.customers(id),
    amount numeric(12,2) NOT NULL
);

CREATE INDEX orders_customer_idx
    ON public.orders(customer_id);

ALTER TABLE public.orders
    ENABLE ROW LEVEL SECURITY;
