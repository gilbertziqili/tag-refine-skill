---
name: tag-refine-v1
description: Tag every slide in a rendered deck for the admin library. Reuse DeckBuilder type/subtype/media heuristics, leave free_tags unchanged, and resolve customer tags with Story > slide content > deck metadata priority.
---

# Tag Refine v1

Use this skill when a user wants to import or retag a deck in the slide admin.

The output scope is exactly five admin fields: `type_tag`, `subtype_tag`,
`customer_tag`, `media_tag`, and `free_tags`. Do not change `title`.

## Workflow

1. Read every slide's title and body text, plus deck metadata and Story ranges.
2. Visually inspect the rendered thumbnail for every slide. Look specifically
   for customer/company logos, branded UI, packaging, store scenes, and other
   direct business evidence. The footer/logo of the deck producer is not a
   customer signal by itself.
3. Reuse the legacy DeckBuilder heuristics for type, subtype, and media.
4. Leave `free_tags` unchanged in v1.
5. Resolve customer in this strict order:
   - Story customer, when the slide belongs to an explicitly named company case;
   - an unambiguous customer logo or branded visual on the slide;
   - company evidence in the slide title/body;
   - deck filename, first-slide title, or mounted folder name.
6. Write a reviewable proposal before applying changes. Each row must include
   the old value, proposed value, source layer, confidence, and evidence.
7. Apply only after the proposal is inspected or the caller explicitly asks
   for `--write`.

## Prototype runner

From the repository root:

```bash
python3 tag_decks.py \
  --db library/db/data/slides.db \
  --repo . \
  --report tag-review-v1.md
```

Add `--write` to update the database. The runner is idempotent and does not
modify `free_tags`.

