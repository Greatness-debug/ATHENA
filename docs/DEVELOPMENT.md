
# JARVIS — Development Standards

## 1. Primary Language

Python 3.12 is the primary development language.

Use clear, readable and maintainable Python code.

## 2. Project Structure

- `core/` — Application lifecycle and orchestration.
- `config/` — Settings and configuration management.
- `memory/` — Persistent memory and retrieval.
- `tools/` — Registered capabilities and external integrations.
- `voice/` — Speech recognition, wake word and speech synthesis.
- `ui/` — Desktop interface and animated orb.
- `tests/` — Automated tests.
- `docs/` — Technical documentation.
- `main.py` — Application entry point.

New capabilities should be added as modules without duplicating the central intelligence system.

## 3. Code Quality

- Use descriptive names.
- Keep functions focused on one responsibility.
- Add type hints where practical.
- Handle expected errors explicitly.
- Avoid unnecessary complexity.
- Document important interfaces and security-sensitive behaviour.

## 4. Dependencies

- Install only dependencies required by an approved development task.
- Use compatible package versions.
- Keep dependencies recorded in `requirements.txt`.
- Avoid unnecessary or duplicate packages.
- Verify hardware compatibility before installing resource-intensive software.

## 5. Configuration and Secrets

- Keep configuration separate from application logic.
- Never hardcode API keys or passwords.
- Use environment variables or an appropriate secure credential store.
- Include safe example configuration without real secrets.
- Never commit `.env` files or credentials to version control.

## 6. Logging and Error Handling

- Use Python's logging system rather than relying on print statements for application logging.
- Provide useful error messages.
- Avoid exposing secrets or sensitive information in logs.
- Do not silently ignore important failures.
- Preserve security checks during recovery.

## 7. Testing

- Write tests for important functions.
- Test permission enforcement before allowing tools to perform actions.
- Test failure and cancellation scenarios.
- Verify integrations independently before connecting them.
- Run relevant tests after significant changes.

## 8. Version Control

Use Git to track changes and maintain recoverable checkpoints.

Commit stable milestones.

Never overwrite a working version without an appropriate recovery path.

## 9. Hardware Awareness

## 9. Adaptive Hardware and Resource Management

JARVIS must be hardware-aware without being hardware-limited.

- Detect available CPU, RAM, GPU and VRAM resources.
- Select suitable execution strategies based on available resources.
- Support local AI models, cloud AI services and hybrid processing.
- Delegate demanding workloads to compatible external services when appropriate.
- Allow users to configure their preferred processing strategy.
- Adapt automatically when hardware resources change.
- Support future hardware upgrades without architectural redesign.
- Avoid permanently restricting capabilities based on the development machine.
- Provide graceful alternatives when a particular execution method is unavailable.

The current development computer is a testing environment, not a permanent hardware specification or capability ceiling.

## 10. Development Principle

Build, test and verify each component before expanding the system.

Prioritise a working, secure and maintainable assistant over unnecessary complexity.
