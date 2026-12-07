BEGIN;
SELECT pg_advisory_xact_lock(574203168);
SET LOCAL search_path TO public, extensions;

ALTER TABLE public.document_chunks ALTER COLUMN embedding DROP NOT NULL;

CREATE OR REPLACE FUNCTION public.verirag_keyword_chunks(
    target_document uuid,
    question text,
    result_limit integer,
    owner_hash text
)
RETURNS TABLE (id uuid, page_number integer, chunk_index integer, content text, rrf_score double precision)
LANGUAGE sql
STABLE
SET search_path = public, extensions, pg_temp
AS $$
    WITH lexemes AS (
        SELECT unnest(tsvector_to_array(to_tsvector('english', question))) AS word
    ), input AS (
        SELECT string_agg(quote_literal(word), ' | ')::tsquery AS terms FROM lexemes
    ), ranked AS (
        SELECT c.id, c.page_number, c.chunk_index, c.content,
            row_number() OVER (
                ORDER BY ts_rank_cd(c.verirag_search_text, i.terms) DESC, c.chunk_index, c.id
            ) AS position
        FROM public.document_chunks AS c
        JOIN public.documents AS d ON d.id = c.document_id
        CROSS JOIN input AS i
        WHERE c.document_id = target_document AND d.workspace_hash = owner_hash
            AND c.verirag_search_text @@ i.terms
    )
    SELECT r.id, r.page_number, r.chunk_index, r.content, (1.0 / (60 + r.position))::double precision
    FROM ranked AS r
    ORDER BY r.position
    LIMIT greatest(1, least(result_limit, 10));
$$;

REVOKE ALL ON FUNCTION public.verirag_keyword_chunks(uuid, text, integer, text) FROM PUBLIC;
DO $$
DECLARE
    api_role text;
BEGIN
    FOR api_role IN SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated', 'service_role')
    LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION public.verirag_keyword_chunks(uuid, text, integer, text) FROM %I', api_role);
    END LOOP;
END;
$$;

COMMIT;
