"""_queuemerge: the three-way merge of one single-track queue file.

`cepa run land` merges the run branch into the clone, and both sides can have
written the same `queue.yaml` (the clone through `cepa-queue finish`, the branch
through the run). Only `cepa-queue` writes that file, so its conflicts have a
mechanical resolution: join the two plans item by item instead of line by line.

This module is the pure logic: plans in (dicts: base, ours, theirs), merged plan
out, plus the human-readable list of what was joined, or the list of reasons it
cannot decide. It reads and writes no file and runs no git; `cepa-queue
resolve-conflict` does the I/O around it.

The rules, per item (matched by `id`):

  * A field equal to the base on one side takes the other side's value. That
    alone covers an owner's answer that closed a `human_pending`, or a `done`
    item reopened on one side.
  * Both sides changed the same field differently:
      - `status`: the most advanced wins, pending < in_progress < blocked <
        done. Any state against `dropped` cannot be decided.
      - `claimed_by` and `head_commit` belong to a state: they come from the
        side whose status won. With equal statuses they cannot be decided,
        except `head_commit` of the same `done`: ours stays and the other SHA
        goes into the evidence. An
        item that ends not `in_progress` carries no `claimed_by` and one that
        ends in another state than `done` no `head_commit`, as `cepa-queue
        finish` leaves it.
      - `evidence`: both texts kept, the winner's first.
      - `decisions`, `pendencias`, `finish_recusado`, `anotacoes`: union; a
        `pendencias` entry resolved on one side is resolved (matched by
        `texto`).
      - `blocked_by`: a set merge against the base.
      - `human_pending` with `route_kind`, `owner_question`, `owner_summary`
        move as ONE group; two different routes, or one open against one
        closed, cannot be decided: an open route never vanishes silently.
      - any other field (`title`, `why`, `block`, unknown ones) cannot be
        decided.
  * An item new on one side is inserted after its predecessor in that side's
    order. An item removed on one side is removed when the other side left it
    unchanged, and cannot be decided otherwise.
  * The order of the items in common follows the side that changed it; both
    sides reordering them differently cannot be decided.
  * The header keys are merged the same way, `blocks:` by block `id`.
"""
import copy

MISSING = object()
RANK = {"pending": 0, "in_progress": 1, "blocked": 2, "done": 3}
STATE_FIELDS = ("claimed_by", "head_commit")
ROUTE_FIELDS = ("human_pending", "route_kind", "owner_question", "owner_summary")
UNION_LISTS = ("decisions", "pendencias", "finish_recusado", "anotacoes")


def _show(value, limit=70):
    text = "<ausente>" if value is MISSING else repr(value)
    return text if len(text) <= limit else text[:limit - 3] + "..."


def pick(base, ours, theirs):
    """(value, how). `how`: "same" (both sides equal), "ours"/"theirs" (the
    other side still has the base), or None when both changed differently."""
    if ours == theirs:
        return ours, "same"
    if ours == base:
        return theirs, "theirs"
    if theirs == base:
        return ours, "ours"
    return MISSING, None


def _open_route(group):
    return group[0] not in (MISSING, None, "")


def _status_of(item_id, base, ours, theirs, labels, problems):
    """(status, winner) with winner "o", "t" or None (the two sides agree)."""
    so, st = ours.get("status", MISSING), theirs.get("status", MISSING)
    sb = base.get("status", MISSING)
    value, how = pick(sb, so, st)
    if how == "same":
        return value, None
    if how == "ours":
        return value, "o"
    if how == "theirs":
        return value, "t"
    if so == "dropped" or st == "dropped":
        problems.append(
            f"item {item_id}: `status` {_show(so)} ({labels[0]}) contra {_show(st)} "
            f"({labels[1]}), e um deles é `dropped`: abandonar e marcar são "
            "decisões que se anulam, nenhum lado foi escolhido")
        return MISSING, None
    if so not in RANK or st not in RANK:
        problems.append(f"item {item_id}: `status` fora do vocabulário "
                        f"({_show(so)} contra {_show(st)}), nenhum lado foi escolhido")
        return MISSING, None
    return (so, "o") if RANK[so] > RANK[st] else (st, "t")


def _join_text(first, second):
    first, second = str(first or "").strip(), str(second or "").strip()
    if not first or not second or second in first:
        return first or second
    if first in second:
        return second
    return first + "\n\n" + second


def _union_points(first, second):
    out = [copy.deepcopy(e) for e in first]
    where = {e.get("texto"): i for i, e in enumerate(out)
             if isinstance(e, dict) and e.get("texto")}
    for e in second:
        if isinstance(e, dict) and e.get("texto") in where:
            i = where[e["texto"]]
            if e.get("resolvida_em") and not out[i].get("resolvida_em"):
                out[i] = copy.deepcopy(e)
        elif e not in out:
            out.append(copy.deepcopy(e))
            if isinstance(e, dict) and e.get("texto"):
                where[e["texto"]] = len(out) - 1
    return out


def _union(first, second):
    first = first if isinstance(first, list) else []
    second = second if isinstance(second, list) else []
    return _union_points(first, second)


def _merge_set_list(base, ours, theirs):
    base, ours, theirs = (x if isinstance(x, list) else [] for x in (base, ours, theirs))
    removed_o = [x for x in base if x not in ours]
    removed_t = [x for x in base if x not in theirs]
    out = [x for x in ours if x not in removed_t]
    out += [x for x in theirs if x not in out and x not in removed_o]
    return out


def merge_item(item_id, base, ours, theirs, labels, problems, notes):
    """The merged item, or None after appending the reasons to `problems`.
    `base` is {} when the item is new on both sides. When the two sides differ,
    `notes` gets one line saying which fields came from where."""
    from_side = {"o": [], "t": [], "both": []}

    def fail(text):
        problems.append(f"item {item_id}: {text}")

    def took(key, how):
        if how == "ours":
            from_side["o"].append(key)
        elif how == "theirs":
            from_side["t"].append(key)

    status, winner = _status_of(item_id, base, ours, theirs, labels, problems)
    if status is MISSING and "status" in {**base, **ours, **theirs}:
        return None
    crossed = winner is not None and ours.get("status") != theirs.get("status")
    keys = list(ours) + [k for k in theirs if k not in ours]
    merged, route_done, ok, other_sha = {}, False, True, None
    for key in keys:
        o, t, b = (x.get(key, MISSING) for x in (ours, theirs, base))
        if key == "status":
            value = status
            if crossed:
                from_side["both"].append(
                    f"status `{status}` ({labels[0]}: {_show(o)}, "
                    f"{labels[1]}: {_show(t)})")
            elif o != t:
                took(key, "ours" if winner == "o" else "theirs")
        elif key in ROUTE_FIELDS:
            if route_done:
                continue
            route_done = True
            go, gt, gb = (tuple(x.get(f, MISSING) for f in ROUTE_FIELDS)
                          for x in (ours, theirs, base))
            group, how = pick(gb, go, gt)
            if how is None:
                if _open_route(go) or _open_route(gt):
                    fail("a rota para o dono (`human_pending` e os campos da "
                         "pergunta) mudou diferente nos dois lados e uma delas "
                         f"está aberta ({_show(go[0])} em {labels[0]}, "
                         f"{_show(gt[0])} em {labels[1]}): uma rota aberta não "
                         "some sem ninguém decidir, nenhum lado foi escolhido")
                    ok = False
                    continue
                how = "theirs" if winner == "t" else "ours"
                group = gt if how == "theirs" else go
            took("rota para o dono", how)
            for f, v in zip(ROUTE_FIELDS, group):
                if v is not MISSING:
                    merged[f] = copy.deepcopy(v)
            continue
        elif key in STATE_FIELDS:
            value, how = pick(b, o, t)
            if how is None:
                if (winner is None and key == "head_commit" and status == "done"
                        and o is not MISSING and t is not MISSING):
                    # The same `done` closed on both sides at different commits:
                    # keep ours, and the other SHA goes into the evidence.
                    value = o
                    other_sha = t
                    from_side["both"].append(
                        f"head_commit {_show(o)} ({labels[0]}) mantido; "
                        f"{_show(t)} ({labels[1]}) vai para a evidence")
                    merged[key] = copy.deepcopy(value)
                    continue
                if winner is None:
                    fail(f"`{key}` mudou diferente nos dois lados "
                         f"({_show(o)} em {labels[0]}, {_show(t)} em {labels[1]}) "
                         "e o `status` é o mesmo nos dois, então não há lado "
                         "vencedor; nenhum foi escolhido")
                    ok = False
                    continue
                how = "theirs" if winner == "t" else "ours"
                value = t if how == "theirs" else o
            took(key, how)
        elif key == "evidence":
            value, how = pick(b, o, t)
            if how is None:
                first, second = (t, o) if winner == "t" else (o, t)
                value = _join_text(first, second)
                from_side["both"].append("evidence dos dois lados juntas")
            else:
                took(key, how)
        elif key in UNION_LISTS:
            value, how = pick(b, o, t)
            if how is None:
                value = _union(o, t)
                from_side["both"].append(f"{key} dos dois lados juntas")
            else:
                took(key, how)
        elif key == "blocked_by":
            value, how = pick(b, o, t)
            if how is None:
                value = _merge_set_list(b, o, t)
                from_side["both"].append("blocked_by juntado contra a base")
            else:
                took(key, how)
        else:
            value, how = pick(b, o, t)
            if how is None:
                fail(f"o campo `{key}` mudou diferente nos dois lados "
                     f"({_show(o)} em {labels[0]}, {_show(t)} em {labels[1]}); "
                     "nenhum foi escolhido")
                ok = False
                continue
            took(key, how)
        if value is not MISSING:
            merged[key] = copy.deepcopy(value)
    if not ok:
        return None
    if other_sha is not None and str(other_sha) not in str(merged.get("evidence") or ""):
        merged["evidence"] = _join_text(
            merged.get("evidence"), f"head_commit de {labels[1]}: {other_sha}")
    if merged.get("status") != "in_progress":
        merged.pop("claimed_by", None)
    if crossed and merged.get("status") != "done":
        merged.pop("head_commit", None)
    parts = list(from_side["both"])
    for side, label in (("o", labels[0]), ("t", labels[1])):
        if from_side[side]:
            parts.append(", ".join(from_side[side]) + f" de {label}")
    if parts:
        notes.append(f"item {item_id}: " + "; ".join(parts))
    return merged


def _index(entries, side, noun, problems):
    by_id, order = {}, []
    for e in entries if isinstance(entries, list) else []:
        ident = e.get("id") if isinstance(e, dict) else None
        if ident in (None, ""):
            problems.append(f"{side}: há {noun} sem `id`, não dá para casar com o outro lado")
            continue
        if str(ident) in by_id:
            problems.append(f"{side}: {noun} `{ident}` repetido")
            continue
        by_id[str(ident)] = e
        order.append(str(ident))
    return by_id, order


def _merge_entries(base_list, ours_list, theirs_list, merge_one, noun, labels,
                   problems, joined):
    b_idx, b_order = _index(base_list, "base", noun, problems)
    o_idx, o_order = _index(ours_list, labels[0], noun, problems)
    t_idx, t_order = _index(theirs_list, labels[1], noun, problems)
    if problems:
        return None
    both = [i for i in o_order if i in t_idx]
    ro, rt = both, [i for i in t_order if i in o_idx]
    rb = [i for i in b_order if i in set(both)]
    if ro == rt or rt == rb:
        order = ro
    elif ro == rb:
        order = rt
    else:
        problems.append(f"os dois lados reordenaram de forma diferente os {noun}s "
                        "que têm em comum; nenhuma ordem foi escolhida")
        return None
    merged = {}
    for i in order:
        merged[i] = merge_one(i, b_idx.get(i, {}), o_idx[i], t_idx[i])
    only = {"o": [i for i in o_order if i not in t_idx],
            "t": [i for i in t_order if i not in o_idx]}
    kept = {"o": [], "t": []}
    for side, idx, other, name in (("o", o_idx, t_idx, labels[1]),
                                   ("t", t_idx, o_idx, labels[0])):
        for i in only[side]:
            if i in b_idx:
                if idx[i] == b_idx[i]:
                    # only on this side and in the base: the other side removed it
                    joined.append(f"{noun} {i}: removido em {name}, igual à base aqui; removido")
                else:
                    problems.append(
                        f"{noun} {i}: {name} removeu e o outro lado alterou; "
                        "nem o removido nem o alterado foi escolhido")
            else:
                kept[side].append(i)
                joined.append(f"{noun} {i}: novo em {labels[0] if side == 'o' else labels[1]}; mantido")
    if problems:
        return None
    result = list(order)
    for side, idx, side_order in (("o", o_idx, o_order), ("t", t_idx, t_order)):
        for n, i in enumerate(side_order):
            if i not in kept[side]:
                continue
            pred = next((p for p in reversed(side_order[:n]) if p in result), None)
            pos = 0 if pred is None else result.index(pred) + 1
            if side == "t":
                while pos < len(result) and result[pos] in kept["o"]:
                    pos += 1
            result.insert(pos, i)
            merged[i] = copy.deepcopy(idx[i])
    return [merged[i] for i in result]


def merge_plans(base, ours, theirs, labels=("destino", "branch")):
    """(plan, joined, reasons). `base` may be None (add/add). With any reason the
    plan is None and nothing was decided; `joined` is then not meaningful."""
    base = base if isinstance(base, dict) else {}
    problems, joined = [], []
    if not isinstance(ours, dict) or not isinstance(theirs, dict):
        return None, [], ["um dos lados não é um plano legível (não é um mapa YAML)"]

    def merge_item_of(i, b, o, t):
        return merge_item(i, b, o, t, labels, problems, joined)

    def merge_block(i, b, o, t):
        value, how = pick(b if b else MISSING, o, t)
        if how is None:
            problems.append(f"bloco {i}: mudou diferente nos dois lados; "
                            "nenhum foi escolhido")
            return o
        if how in ("ours", "theirs"):
            joined.append(f"bloco {i}: vindo de "
                          f"{labels[0] if how == 'ours' else labels[1]}")
        return value

    items = _merge_entries(base.get("items"), ours.get("items"), theirs.get("items"),
                           merge_item_of, "item", labels, problems, joined)
    merged = {}
    keys = list(ours) + [k for k in theirs if k not in ours]
    for key in keys:
        if key == "items":
            merged[key] = items
            continue
        if key == "blocks":
            blocks = _merge_entries(base.get("blocks"), ours.get("blocks"),
                                    theirs.get("blocks"), merge_block, "bloco",
                                    labels, problems, joined)
            if blocks is not None:
                merged[key] = blocks
            continue
        value, how = pick(base.get(key, MISSING), ours.get(key, MISSING),
                          theirs.get(key, MISSING))
        if how is None:
            problems.append(f"cabeçalho: `{key}` mudou diferente nos dois lados "
                            f"({_show(ours.get(key))} em {labels[0]}, "
                            f"{_show(theirs.get(key))} em {labels[1]}); nenhum "
                            "foi escolhido")
        elif value is not MISSING:
            if how in ("ours", "theirs"):
                joined.append(f"cabeçalho: `{key}` vindo de "
                              f"{labels[0] if how == 'ours' else labels[1]}")
            merged[key] = copy.deepcopy(value)
    if problems:
        return None, [], problems
    return merged, joined, []
