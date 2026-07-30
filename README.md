# Tag Refine v1

Shareable Codex skill for tagging every slide in an admin deck library.

It covers `type_tag`, `subtype_tag`, `customer_tag`, `media_tag`, and preserves `free_tags`.
Customer priority is Story > visible brand/logo evidence > slide text > deck metadata.

## Try it

Copy [SKILL.md](./SKILL.md) into your Codex skills directory. The prototype runner is [tag_decks.py](./tag_decks.py).

It writes a review-first report by default:

```bash
python3 tag_decks.py --db library/db/data/slides.db --repo . --report tag-review-v1.md
```

Add `--write` only after reviewing the proposal.
