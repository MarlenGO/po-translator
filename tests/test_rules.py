"""Правила проверки перевода и автоисправления."""
import pytest

from app.rules import ERROR, RULES, WARNING, Context, check, fix_all, placeholders

EN = Context(lang="en")
KK = Context(lang="kk")


def rules_of(source, tr, ctx=EN):
    return {(i.rule, i.level) for i in check(source, tr, ctx)}


def test_good_translation_has_no_issues():
    src = 'Приказ от {DateTime("DD.MM.YYYY",{$terminationContractDate})} для {$employee.__name}<br/>'
    tr = 'Order dated {DateTime("DD.MM.YYYY",{$terminationContractDate})} for {$employee.__name}<br/>'
    assert check(src, tr, EN) == []


def test_placeholders_nested_and_printf():
    text = 'A {DateTime("DD.MM",{$d})} B {$x} {{y}} ${z} %s %(name)s %1$d 50% done %%'
    assert [p[2] for p in placeholders(text)] == [
        '{DateTime("DD.MM",{$d})}', "{$x}", "{{y}}", "${z}", "%s", "%(name)s", "%1$d"]


@pytest.mark.parametrize("tr, expected_fix", [
    # Яндекс вставил пробел внутрь переменной — реальный случай из выгрузки
    ("Payment: {$PaymentType. nameRU}", "Payment: {$PaymentType.nameRU}"),
    # «перевёл» имя переменной
    ("Payment: {$ТипОплаты.nameRU}", "Payment: {$PaymentType.nameRU}"),
])
def test_changed_variable_is_restored(tr, expected_fix):
    src = "Оплата: {$PaymentType.nameRU}"
    issues = check(src, tr, EN)
    assert any(i.rule == "variables" and "изменена" in i.message for i in issues)
    assert fix_all(src, tr, EN) == expected_fix


def test_lost_and_extra_variables_are_not_autofixed():
    issues = check("Сотрудник {$a} и {$b}", "Employee {$a}", EN)
    assert any("Потеряна переменная: {$b}" in i.message for i in issues)
    assert all(i.fix is None for i in issues if i.rule == "variables")
    issues = check("Сотрудник", "Employee {$x}", EN)
    assert any("Лишняя переменная: {$x}" in i.message for i in issues)


def test_two_changed_variables_restored_in_order():
    src = "{$a.b} и {$c.d}"
    tr = "{$a. b} and {$c. d}"
    assert fix_all(src, tr, EN) == "{$a.b} and {$c.d}"


def test_tags():
    assert fix_all("Текст<br/>дальше", "Text< br/>further", EN) == "Text<br/>further"
    issues = check("Текст<br/>дальше<b>жирный</b>", "Text further<b>bold</b>", EN)
    assert any(i.rule == "tags" and "Потерян тег: <br/>" in i.message for i in issues)


def test_brackets_and_quotes():
    assert ("brackets", ERROR) in rules_of("Готово (да)", "Done (yes")
    assert ("brackets", ERROR) not in rules_of("Смайл :)", "Smile :)")   # как в оригинале — не ошибка
    assert ("quotes", ERROR) in rules_of('Кнопка "OK"', 'Button "OK')
    assert ("quotes", ERROR) in rules_of("Кнопка «OK»", "Button «OK")


def test_empty_and_fuzzy():
    assert rules_of("Текст", "") == {("empty", ERROR)}
    assert ("fuzzy", WARNING) in rules_of("Текст", "Text", Context("en", fuzzy=True))


def test_untranslated():
    assert ("untranslated", WARNING) in rules_of("Проверить", "Проверить")
    assert ("untranslated", WARNING) in rules_of("Описание задачи", "Task описание")
    # переменная с русскими буквами — это не «не переведено»
    assert ("untranslated", WARNING) not in rules_of("Поле {$поле}", "Field {$поле}")
    # в казахском кириллица — норма
    assert ("untranslated", WARNING) not in rules_of("Описание задачи", "Тапсырма сипаттамасы", KK)
    assert ("untranslated", WARNING) not in rules_of("ID", "ID")


def test_edges_double_spaces_newlines_punctuation():
    assert fix_all("Регистрация документа ", "Document registration", EN) == "Document registration "
    assert fix_all(" Поле", "Field  name", EN) == " Field name"
    assert ("newlines", WARNING) in rules_of("a\nb\nc", "a\nb c")
    assert ("punctuation", WARNING) in rules_of("Поле:", "Field")
    assert ("punctuation", WARNING) not in rules_of("Загрузка...", "Loading…")
    # \n по краям — ошибка (msgfmt не примет)
    assert ("edges", ERROR) in rules_of("Текст\n", "Text")


def test_fix_touches_only_its_rule():
    src, tr = "Поле: {$a.b} ", "Field:  {$a. b}"
    assert fix_all(src, tr, EN, only="variables") == "Field:  {$a.b}"
    assert fix_all(src, tr, EN) == "Field: {$a.b} "


def test_every_rule_has_russian_title():
    for r in RULES.values():
        assert r.title and r.level in (ERROR, WARNING)
