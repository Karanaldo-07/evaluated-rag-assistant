BEGIN;
SELECT pg_advisory_xact_lock(574203168);

CREATE EXTENSION IF NOT EXISTS vector;
SET LOCAL search_path TO public, extensions;

CREATE TABLE IF NOT EXISTS public.documents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    title text NOT NULL,
    page_count integer NOT NULL CHECK (page_count > 0),
    is_demo boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.documents ADD COLUMN IF NOT EXISTS workspace_hash text;

CREATE TABLE IF NOT EXISTS public.document_chunks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id uuid NOT NULL REFERENCES public.documents(id) ON DELETE CASCADE,
    page_number integer NOT NULL CHECK (page_number > 0),
    chunk_index integer NOT NULL CHECK (chunk_index >= 0),
    content text NOT NULL,
    embedding vector(768) NOT NULL,
    UNIQUE (document_id, chunk_index)
);

ALTER TABLE public.document_chunks ADD COLUMN IF NOT EXISTS verirag_search_text tsvector
    GENERATED ALWAYS AS (to_tsvector('english', content)) STORED;

CREATE INDEX IF NOT EXISTS verirag_documents_workspace_idx
    ON public.documents (workspace_hash, created_at DESC);
CREATE INDEX IF NOT EXISTS verirag_chunks_document_idx
    ON public.document_chunks (document_id);
CREATE INDEX IF NOT EXISTS verirag_chunks_search_idx
    ON public.document_chunks USING gin (verirag_search_text);
CREATE INDEX IF NOT EXISTS verirag_chunks_embedding_idx
    ON public.document_chunks USING hnsw (embedding vector_cosine_ops);

CREATE OR REPLACE FUNCTION public.verirag_search_chunks(
    target_document uuid,
    question text,
    query_embedding vector,
    result_limit integer,
    owner_hash text
)
RETURNS TABLE (id uuid, page_number integer, chunk_index integer, content text, rrf_score double precision)
LANGUAGE sql
STABLE
SET search_path = public, extensions, pg_temp
AS $$
    WITH input AS (
        SELECT websearch_to_tsquery('english', question) AS terms
    ), authorized AS (
        SELECT d.id FROM public.documents AS d
        WHERE d.id = target_document AND d.workspace_hash = owner_hash
    ), semantic AS (
        SELECT c.id, row_number() OVER (ORDER BY c.embedding <=> query_embedding, c.id) AS position
        FROM public.document_chunks AS c JOIN authorized AS a ON a.id = c.document_id
        ORDER BY c.embedding <=> query_embedding, c.id
        LIMIT 40
    ), lexical AS (
        SELECT c.id, row_number() OVER (ORDER BY ts_rank_cd(c.verirag_search_text, i.terms) DESC, c.id) AS position
        FROM public.document_chunks AS c JOIN authorized AS a ON a.id = c.document_id
        CROSS JOIN input AS i
        WHERE c.verirag_search_text @@ i.terms
        ORDER BY ts_rank_cd(c.verirag_search_text, i.terms) DESC, c.id
        LIMIT 40
    ), ranked AS (
        SELECT coalesce(s.id, l.id) AS chunk_id,
            coalesce(1.0 / (60 + s.position), 0) + coalesce(1.0 / (60 + l.position), 0) AS score
        FROM semantic AS s FULL JOIN lexical AS l ON l.id = s.id
    )
    SELECT c.id, c.page_number, c.chunk_index, c.content, r.score::double precision
    FROM ranked AS r JOIN public.document_chunks AS c ON c.id = r.chunk_id
    ORDER BY r.score DESC, c.chunk_index, c.id
    LIMIT greatest(1, least(result_limit, 10));
$$;

ALTER TABLE public.documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.document_chunks ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.documents, public.document_chunks FROM PUBLIC;
REVOKE ALL ON FUNCTION public.verirag_search_chunks(uuid, text, vector, integer, text) FROM PUBLIC;

-- Supabase assigns privileges to API roles by default on some projects.
DO $$
DECLARE
    api_role text;
    search_function regprocedure;
BEGIN
    FOR search_function IN
        SELECT p.oid::regprocedure FROM pg_proc AS p
        WHERE p.pronamespace = 'public'::regnamespace
            AND p.proname IN ('hybrid_search_chunks', 'verirag_search_chunks')
    LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC', search_function);
        FOR api_role IN SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated', 'service_role')
        LOOP
            EXECUTE format('REVOKE ALL ON FUNCTION %s FROM %I', search_function, api_role);
        END LOOP;
    END LOOP;

    FOR api_role IN SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated', 'service_role')
    LOOP
        EXECUTE format('REVOKE ALL ON public.documents, public.document_chunks FROM %I', api_role);
    END LOOP;
END;
$$;

COMMIT;
