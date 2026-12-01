from collections import Counter
from math import sqrt
import re

from ..model import Candidate
from .contracts import normalized


FOLLOWUPS = ('那', '这', '其', '上述', 'what about', 'and ', '之后', '需要')


def tokens(value):
    result = []
    for run in re.findall(r'[^\W_]+', normalized(value)):
        if '\u3400' <= run[0] <= '\u9fff':
            result.extend(run[i:i+2] for i in range(len(run)-1))
            if len(run) == 1:
                result.append(run)
        else:
            result.append(run)
    return result


def sections(body):
    for match in re.finditer(r'[^\n。！？.!?；;]+[。！？.!?；;]?', body):
        value = match.group(0).strip()
        if not value:
            continue
        begin = match.start() + len(match.group(0)) - len(match.group(0).lstrip())
        end = begin + len(value)
        yield begin, end, dict(Counter(tokens(value)))


def rebuild(document):
    return {'sections': list(sections(document['body']))[:150],
            'caption': sorted(set(tokens(document['title'])))}


def build(rows, policy, previous, changed):
    # A dictionary change invalidates every stored span: old offsets were computed
    # against the prior tokenisation, so nothing may be reused (TRAP-54).
    reuse = previous.get('paragraphs', {}) if previous else {}
    if reuse and (previous.get('aliases') != policy.aliases
                  or previous.get('limit') != policy.term_cap):
        reuse = {}
    touched = set(changed)
    paragraphs = {}
    for key, document in rows.items():
        stale = reuse.get(key)
        # An untouched clause keeps its original spans; a revised one is rebuilt
        # from the new body so citations slice the current text.
        if stale is not None and key not in touched:
            paragraphs[key] = stale
        else:
            paragraphs[key] = rebuild(document)
    return {'paragraphs': paragraphs, 'aliases': policy.aliases, 'limit': policy.term_cap}


def dot(probe, terms):
    if not probe or not terms:
        return 0.0
    overlap = sum(min(count, terms.get(token, 0)) for token, count in probe.items())
    return overlap / sqrt(sum(probe.values()) * sum(terms.values()))


def expand(index, request):
    question = normalized(request.query)
    canonical = index['aliases'].get(question, question)
    main = tokens(canonical)[:index['limit']]
    context = normalized(request.follow_up)
    if context and question.startswith(FOLLOWUPS):
        prior = index['aliases'].get(context, context)
        main.extend(tokens(prior)[:index['limit']])
    return Counter(set(main))


def agreement(wanted, sentence, prior):
    raw = dot(wanted,sentence)
    if raw == 0 and prior < .65:
        return 0, 0
    remaining = wanted.keys() & sentence.keys()
    distinct = len(remaining)
    weight = .73*raw + .19*prior + .08*distinct/len(wanted)
    return weight, distinct


def avoid_repeated_spans(candidates):
    cuts, emitted = [], set()
    for weight, begin, finish, overlap, terms in sorted(candidates,key=lambda part:(-part[0],part[1])):
        signature = tuple(sorted(terms.items()))
        if signature in emitted:
            continue
        emitted.add(signature)
        cuts.append({'type':'passage','begin':begin,'end':finish,'match':round(weight,6),'matched_terms':overlap})
        if len(cuts) == 2:
            return tuple(cuts)
    return tuple(cuts)


def query(index, rows, request):
    wanted = expand(index, request)
    if not wanted:
        return []
    matches = []
    for key, entry in index['paragraphs'].items():
        if key not in rows:
            continue
        possible = []
        prior = len(wanted.keys() & set(entry['caption'])) / len(wanted)
        for start, end, sentence in entry['sections']:
            score, matched = agreement(wanted,sentence,prior)
            if score:
                possible.append((score,start,end,matched,sentence))
        if not possible:
            continue
        citations = avoid_repeated_spans(possible)
        support = max(fragment[0] for fragment in possible)
        matches.append(Candidate(key,rows[key],support,citations,source='passages'))
    return matches
