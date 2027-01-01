"""Small deterministic technical vocabulary for local memory retrieval."""

# cspell:ignoreRegExp /[А-Яа-яЁё]+/g

from __future__ import annotations

import re

from cortex.retrieval.bm25 import rank, tokenize

# AI: These explicit Russian prefixes expand common technical concepts. They
# add no model, external service, index, or system-language dependency.
_ALIASES: dict[str, tuple[str, ...]] = {
    "архив": ("archive",),
    "баз": ("database",),
    "безопас": ("safe", "security"),
    "блокир": ("block", "lock"),
    "ветв": ("branch",),
    "ввод": ("input",),
    "верси": ("version",),
    "возобнов": ("resume",),
    "восстанов": ("restore", "recovery"),
    "время": ("time",),
    "вход": ("entry", "input"),
    "выгруз": ("export",),
    "выход": ("exit", "output"),
    "данн": ("data",),
    "действ": ("action",),
    "деньг": ("cash", "fund"),
    "документ": ("document",),
    "доход": ("income", "return"),
    "доступ": ("access", "available"),
    "закры": ("close",),
    "зависим": ("dependency",),
    "задерж": ("delay",),
    "задани": ("task",),
    "замен": ("replacement", "replace"),
    "запис": ("record", "write"),
    "запуск": ("launch", "run"),
    "запрос": ("query", "request"),
    "измени": ("change",),
    "измен": ("change",),
    "исполн": ("execution", "execute"),
    "источник": ("source",),
    "качеств": ("quality",),
    "капитал": ("capital",),
    "код": ("code",),
    "количеств": ("quantity", "count"),
    "копир": ("copy", "replica"),
    "копи": ("copy",),
    "лимит": ("limit",),
    "метк": ("label",),
    "модел": ("model",),
    "момент": ("time", "timing"),
    "наблюден": ("observation",),
    "настрой": ("configuration",),
    "независ": ("independent",),
    "обнов": ("update",),
    "обуч": ("training", "fit"),
    "операц": ("operation",),
    "оповещ": ("notification",),
    "ошиб": ("error", "failure"),
    "пакет": ("package",),
    "памят": ("memory",),
    "пар": ("pair",),
    "перерыв": ("pause",),
    "перезапуск": ("restart",),
    "перенос": ("transfer",),
    "плагин": ("plugin",),
    "поврежд": ("corruption",),
    "повтор": ("repeat", "retry"),
    "подтвержд": ("verify", "verified"),
    "поиск": ("search",),
    "покуп": ("buy",),
    "получ": ("receive",),
    "позици": ("position",),
    "пользовател": ("user", "operator"),
    "поряд": ("order", "sequence"),
    "правил": ("rule",),
    "предсказ": ("prediction",),
    "прерван": ("interrupted",),
    "прибыл": ("profit",),
    "прогноз": ("forecast",),
    "продаж": ("sell",),
    "продолж": ("continue", "resume"),
    "протокол": ("protocol",),
    "провер": ("check", "verify"),
    "процесс": ("process",),
    "размер": ("size",),
    "размет": ("label",),
    "разреш": ("permission", "approval"),
    "разрыв": ("gap",),
    "ранжир": ("rank",),
    "расчёт": ("calculate",),
    "расчет": ("calculate",),
    "резерв": ("reserve", "backup"),
    "результат": ("result",),
    "решен": ("decision",),
    "руковод": ("instruction",),
    "рын": ("market",),
    "сбой": ("failure",),
    "сделк": ("trade",),
    "сервер": ("server",),
    "сигнал": ("signal",),
    "синхрон": ("synchronization", "synchronized"),
    "сообщен": ("message", "output"),
    "состояни": ("state",),
    "сохран": ("preserve",),
    "срок": ("deadline", "time"),
    "стратег": ("strategy",),
    "сумм": ("total",),
    "схем": ("schema",),
    "тест": ("test",),
    "точн": ("exact",),
    "транзакц": ("transaction",),
    "уведом": ("notification",),
    "удален": ("deletion",),
    "управлен": ("control",),
    "файл": ("file",),
    "фиксир": ("fixed",),
    "финанс": ("fund",),
    "хран": ("storage", "store"),
    "цена": ("price",),
    "частич": ("partial",),
    "чтен": ("read",),
    "шаблон": ("template",),
    "этап": ("phase",),
    "язык": ("language",),
}
_PREFIXES = tuple(sorted(_ALIASES, key=len, reverse=True))
_IDENTIFIER = re.compile(
    r"(?<![\w.])(?:_?[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]+|"
    + r"[A-Za-z_]\w*\.(?:py|swift|md)|[A-Za-z]+[a-z][A-Z][A-Za-z0-9]*|"
    + r"[A-Z]+\d+[A-Za-z0-9]*)"
)


def expand_technical_query(query: str) -> str:
    """Keep the original query and append explicit matching English terms."""
    terms: list[str] = []
    for token in tokenize(query):
        if not any("а" <= character <= "я" or character == "ё" for character in token):
            continue
        normalized = token.replace("ё", "е")
        prefix = next((key for key in _PREFIXES if normalized.startswith(key)), None)
        if prefix is not None:
            terms.extend(_ALIASES[prefix])
    return query + " " + " ".join(dict.fromkeys(terms)) if terms else query


def rank_project_memory(
    query: str, corpus: list[str], top_k: int = 10
) -> list[tuple[int, float]]:
    """Rank local passages, preserving exact identifiers and ordinary BM25."""
    expanded = expand_technical_query(query)
    if expanded != query:
        identifiers = _IDENTIFIER.findall(query)
        if any(identifier in text for identifier in identifiers for text in corpus):
            expanded = query
    return rank(expanded, corpus, top_k=top_k)
