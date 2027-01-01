# BPM Tagger

- Antes de mexer numa área, lê `docs/referencia.md`.
- O núcleo é detetar e gravar o BPM; tudo o resto é opcional e vem desligado.
- Nunca importes módulos opcionais no núcleo.
- Não voltes a pôr aqui downloads nem ligação ao Spotify.
- Não fales de downloads na documentação pública.
- Nunca apagues as tabelas antigas do grabber.
- Sobe `VERSION` só quando for para lançar: publica no Docker Hub.
- Numa versão nova, atualiza `VERSION`, o topo do `README.md` e o `CHANGELOG.md`.
- Se mudar algo visível, atualiza `README.md`, `DOCKERHUB_README.md` e `docs/features.md`.
- Corre `pytest -q`, `ruff check` e, em `frontend/`, `npm test`, `typecheck` e `build`.
