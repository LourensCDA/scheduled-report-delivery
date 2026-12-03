-- Made-up data for a community workshop. No real people, members or suppliers.
-- All times are UTC. South African time (SAST) is UTC+2, so 22:00Z on a Sunday is
-- Monday 00:00 SAST: the rows marked "boundary" check that weeks are cut in SAST.

INSERT INTO stock_item (code, name, reorder_level) VALUES
    ('BIT-007', 'Drill bit set (13 pc)', 2),
    ('GLS-006', 'Safety glasses', 5),
    ('GLU-003', 'Wood glue 500 ml', 10),
    ('HAM-001', 'Claw hammer 450 g', 3),
    ('SND-009', 'Sandpaper pack (assorted)', 15);

INSERT INTO stock_movement (item_code, moved_at, change) VALUES
    -- Opening balances
    ('BIT-007', '2026-11-01T06:00:00Z', 4),
    ('GLS-006', '2026-11-01T06:00:00Z', 12),
    ('GLU-003', '2026-11-01T06:00:00Z', 24),
    ('HAM-001', '2026-11-01T06:00:00Z', 8),
    ('SND-009', '2026-11-01T06:00:00Z', 40),
    -- 2026-W47
    ('GLU-003', '2026-11-18T08:00:00Z', -6),
    ('SND-009', '2026-11-19T09:30:00Z', -10),
    -- 2026-W48
    ('GLS-006', '2026-11-22T22:30:00Z', -2),   -- boundary: Mon 23 Nov 00:30 SAST, in W48
    ('GLU-003', '2026-11-24T09:15:00Z', -10),
    ('GLU-003', '2026-11-25T12:00:00Z', 12),
    ('SND-009', '2026-11-26T07:30:00Z', -18),
    ('BIT-007', '2026-11-27T10:00:00Z', -2),
    ('HAM-001', '2026-11-28T08:00:00Z', -1),
    ('GLS-006', '2026-11-29T21:45:00Z', -6),   -- boundary: Sun 29 Nov 23:45 SAST, in W48
    -- 2026-W49
    ('HAM-001', '2026-11-29T22:10:00Z', 4),    -- boundary: Mon 30 Nov 00:10 SAST, in W49
    ('SND-009', '2026-12-01T09:00:00Z', 30);

INSERT INTO event (id, title, starts_at, capacity) VALUES
    (1, 'Intro to woodturning', '2026-11-17T16:00:00Z', 8),
    (2, 'Bicycle repair basics', '2026-11-24T16:00:00Z', 10),
    (3, '=SUM() basics: spreadsheets for beginners', '2026-11-25T16:30:00Z', 12),
    (4, 'Family pottery morning', '2026-11-28T07:00:00Z', 15),
    (5, 'Late-night star-gazing', '2026-11-29T21:30:00Z', 20),   -- boundary: Sun 23:30 SAST, W48
    (6, 'Midnight kiln unload', '2026-11-29T22:15:00Z', 4),      -- boundary: Mon 00:15 SAST, W49
    (7, 'Soldering for beginners', '2026-11-26T16:00:00Z', 8),   -- nobody came
    (8, 'Sharpening hand tools', '2026-12-01T16:00:00Z', 6);

INSERT INTO attendance (event_id, member_code) VALUES
    (1, 'M001'), (1, 'M002'), (1, 'M003'),
    (2, 'M001'), (2, 'M004'), (2, 'M005'), (2, 'M006'),
    (3, 'M002'), (3, 'M004'), (3, 'M007'),
    (4, 'M003'), (4, 'M008'), (4, 'M009'), (4, 'M010'), (4, 'M011'),
    (5, 'M001'), (5, 'M012'),
    (6, 'M005'), (6, 'M006'),
    (8, 'M001');
