# Koskript for VS Code

Language support for [Koskript](https://koskript.alesis.buzz), the embeddable
scripting language for Python applications.

## Features

- Syntax highlighting for `.kos` scripts and `.kosh` header files.
- Diagnostics with real line/column positions.
- Contextual completion for class and instance members, inheritance,
  `this::` / `super::`, namespaces and the standard library (`array.`,
  `string.`, `bytes.`, `math.`, `map.`, `json.`).
- Document symbols (functions, classes, constants).
- `.kosh` header discovery across the project, including through imports.

## Install

From a VSIX built in this repository:

```bash
cd vscode-koskript
npm install
npx @vscode/vsce package
code --install-extension koskript-1.5.0.vsix
```

## Requirements

No external tools are required. The language server is bundled with the
extension and communicates over stdio.

## Development

```bash
npm install
npm test          # parser, docs, headers and completion checks
npm run package   # produces a .vsix
```

The server sources live in `server/src`, the client entry point in
`client/extension.js`, and the TextMate grammar in
`syntaxes/koskript.tmLanguage.json`.

## Links

- [Language documentation](https://koskript.alesis.buzz)
- [Repository](https://github.com/alesis-buzz/koskript)
- [Issues](https://github.com/alesis-buzz/koskript/issues)

## License

MPL-2.0. See [LICENSE](LICENSE).
