# ArborRelay cross-platform installation prompts

Use the platform-specific prompt in the corresponding adapter folder:

- ChatGPT: ../chatgpt/INSTALL_PROMPT.md
- Claude: ../claude/INSTALL_PROMPT.md
- Grok: ../grok/INSTALL_PROMPT.md
- Kimi Chat: ../kimi-chat/INSTALL_PROMPT.md
- Gemini Spark: ../gemini/INSTALL_PROMPT.md

All three use the same authenticated remote MCP core. The service must be deployed first and each Agent must receive its own bearer token through a secure platform authentication UI. Never put tokens in prompts, source files, Skills, repository issues or chat messages.

Platform installation always requires the account holder to complete the provider's UI confirmation. An AI must never claim it installed a connector when it only generated instructions.
