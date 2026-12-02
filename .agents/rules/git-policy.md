---
name: Git Policy
description: Уровни git-команд для главного агента и субагентов — обязательные, разрешённые, только по фразе владельца, запрещённые.
trigger: always_on
---
# Git-политика

## Обязательно (только чтение)
- Начало работы: `git status --porcelain`, `git rev-parse HEAD`, `git log --oneline -3`.
- После правки: `git status --porcelain`, `git diff --numstat`. Перед коммитом: `git diff`, `git diff --staged`.
- Ссылка на коммит — только после свежего `git show --stat <hash>` в той же сессии.
- Утверждение «кто/когда изменил строку» — `git log -S '<текст>'` + `git blame -L a,b -- <file>`.
- Утверждения об origin — только после `git fetch`.

## Разрешено
`git add <явные пути>`, `git restore --staged <свои пути>`, любые формы чтения `git log`, `git branch` (список), `git stash list`, `git tag` (список), `git shortlog -sn`, `git reflog` (чтение), `git clean -n`, `git rebase --abort`. `git config --list` и `git remote -v` — только через фильтр токенов: `| sed -E 's#://[^@/]+@#://***@#'`.

## Только по фразе владельца (агент сам не выполняет)
commit (токен `Proceed-`), push («разрешаю: push <ветка>»), pull (вместо него `fetch` + `merge --ff-only`), merge (в main — отдельное согласие), switch, `branch <имя>`, `branch -d`, `restore <файл>`, rm, mv, stash/pop/apply, `reset --soft`/`--mixed`, revert, cherry-pick, `rebase <ветка>`/`--continue`, bisect, `tag <имя>`, push тега.

## Запрещено
`git add .`/`-A`, `git commit -a`/`-am`, `git commit --amend`, `git reset --hard`, `git push --force`/`--force-with-lease`, `git clean -fd`/`-fdx`, `git rebase -i`, `git branch -D`, `git stash drop`/`clear`, `git filter-branch`, `git config --global`, `git remote add`/`remove`, `git init`, `git clone`, `git submodule`.

## Как исправлять ошибки
- Ошибку в коммите исправлять новым коммитом и записью в CHANGELOG, не переписывая историю.
- Субагент без run_command git-команды не выполняет: если для вывода нужен git, запросить у главного агента сырой вывод.
- Пробелы guard'а (держатся только этим правилом): `add .`/`-A`, `commit -a`, `commit --amend`, `reset --soft`/`--mixed`.
