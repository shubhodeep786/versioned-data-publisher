-- Approval rules live here, so they hold for every caller, not only this application.
-- Error codes: VP404 not found, VP403 not allowed, VP409 wrong state, VP422 period cannot be fitted.

CREATE FUNCTION version_snapshot(v versions) RETURNS jsonb LANGUAGE sql STABLE AS $$
    SELECT jsonb_build_object(
        'payload', v.payload, 'valid_from', v.valid_from, 'valid_until', v.valid_until,
        'status', v.status, 'revision', v.revision, 'superseded_by', v.superseded_by)
$$;

CREATE FUNCTION decide_version(p_version bigint, p_revision integer, p_approver text, p_approve boolean)
RETURNS integer LANGUAGE plpgsql AS $$
DECLARE
    v_new versions;
    v_old versions;
    v_after versions;
    v_dataset bigint;
BEGIN
    SELECT dataset_id INTO v_dataset FROM versions WHERE id = p_version;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'version % does not exist', p_version USING ERRCODE = 'VP404';
    END IF;
    -- One decision at a time per dataset, so two cannot both fit themselves around the same history.
    PERFORM 1 FROM datasets WHERE id = v_dataset FOR UPDATE;
    SELECT * INTO v_new FROM versions WHERE id = p_version FOR UPDATE;
    IF v_new.revision IS DISTINCT FROM p_revision THEN
        RAISE EXCEPTION 'version % has changed; reload it (now revision %)', p_version, v_new.revision
            USING ERRCODE = 'VP409';
    END IF;
    IF v_new.status <> 'submitted' THEN
        RAISE EXCEPTION 'version % is %', p_version, v_new.status USING ERRCODE = 'VP409';
    END IF;
    IF p_approver IS NULL OR v_new.created_by = p_approver THEN
        RAISE EXCEPTION 'you cannot decide your own change' USING ERRCODE = 'VP403';
    END IF;

    IF p_approve THEN
        FOR v_old IN
            SELECT * FROM versions
            WHERE dataset_id = v_dataset AND status = 'approved' AND superseded_by IS NULL
              AND daterange(valid_from, valid_until, '[]') && daterange(v_new.valid_from, v_new.valid_until, '[]')
            ORDER BY id FOR UPDATE
        LOOP
            IF v_new.valid_until IS NOT NULL
               AND (v_old.valid_until IS NULL OR v_old.valid_until > v_new.valid_until) THEN
                RAISE EXCEPTION 'version % continues past the new end date; extend the new period', v_old.id
                    USING ERRCODE = 'VP422';
            END IF;
            IF v_old.valid_from < v_new.valid_from THEN
                UPDATE versions SET valid_until = v_new.valid_from - 1, revision = revision + 1
                    WHERE id = v_old.id RETURNING * INTO v_after;
                INSERT INTO audit_events (actor, action, dataset_id, version_id, before, after) VALUES
                    (p_approver, 'close superseded', v_dataset, v_old.id,
                     version_snapshot(v_old), version_snapshot(v_after));
            ELSE
                UPDATE versions SET superseded_by = p_version, revision = revision + 1
                    WHERE id = v_old.id RETURNING * INTO v_after;
                INSERT INTO audit_events (actor, action, dataset_id, version_id, before, after) VALUES
                    (p_approver, 'retire superseded', v_dataset, v_old.id,
                     version_snapshot(v_old), version_snapshot(v_after));
            END IF;
        END LOOP;
    END IF;

    UPDATE versions
        SET status = CASE WHEN p_approve THEN 'approved' ELSE 'rejected' END,
            decided_by = p_approver, revision = revision + 1
        WHERE id = p_version RETURNING * INTO v_after;
    INSERT INTO audit_events (actor, action, dataset_id, version_id, before, after) VALUES
        (p_approver, CASE WHEN p_approve THEN 'approve' ELSE 'reject' END, v_dataset, p_version,
         version_snapshot(v_new), version_snapshot(v_after));
    RETURN v_after.revision;
END $$;

-- What was in force on a given day.
CREATE FUNCTION published_as_of(p_dataset bigint, p_day date)
RETURNS TABLE (version_id bigint, payload jsonb, valid_from date, valid_until date) LANGUAGE sql STABLE AS $$
    SELECT v.id, v.payload, v.valid_from, v.valid_until
    FROM versions v
    WHERE v.dataset_id = p_dataset AND v.status = 'approved' AND v.superseded_by IS NULL
      AND p_day BETWEEN v.valid_from AND coalesce(v.valid_until, 'infinity'::date)
$$;
