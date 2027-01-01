# Contributing to DMarket Quantitative Engine (v16.2)

Current as of 2027-01-01 (HEAD `31e1ead7`). Changes: `CHANGELOG.md`.

First off, thank you for considering contributing to DMarket Quantitative Engine! 🎉

## Table of Contents

- [Code of Conduct](#code-of-conduct)
- [Getting Started](#getting-started)
- [Development Workflow](#development-workflow)
- [Code Style](#code-style)
- [Testing](#testing)
- [Pull Request Process](#pull-request-process)
- [Reporting Bugs](#reporting-bugs)
- [Suggesting Features](#suggesting-features)

## Code of Conduct

This project and everyone participating in it is governed by our Code of Conduct. By participating, you are expected to uphold this code.

## Getting Started

### Prerequisites

- Python 3.14 (Docker runtime: `python:3.13-slim`)
- Git
- Docker 20.10+ (optional, for containerized development)

### Setup Development Environment

```bash
# Clone the repository
git clone https://github.com/Dykij/Dmarket_bot.git
cd Dmarket_bot

# Create virtual environment
python -m venv .venv

# Activate virtual environment
# Windows:
.venv\Scripts\activate
# Linux/Mac:
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Pre-commit hooks
pre-commit install

# Run tests
make test
```

### Docker Development

```bash
# Build and run the bot
docker compose up -d

# Run with Telegram admin panel
docker compose --profile telegram up -d

# Watch logs
docker compose logs -f

# Rebuild after source changes
docker compose build --no-cache
```

## Development Workflow

### 1. Create a Branch

Start from `test/intramarket-audit`, not from `main`: `main` is the default branch, but its code is old, and changes are merged into it only with the owner's separate consent.

```bash
# Update the working branch
git checkout test/intramarket-audit
git pull origin test/intramarket-audit

# Create feature branch
git checkout -b feature/your-feature-name

# or for bug fixes
git checkout -b fix/bug-description
```

### 2. Make Changes

- Write code following our [Code Style](#code-style)
- Add tests for new functionality
- Update documentation as needed
- Ensure all tests pass

### Key Modules

- `src/core/target_sniping/` — Trading loop
- `src/api/dmarket_api_client/` — DMarket API client
- `src/risk/` — Risk limits
- `src/db/` — SQLite storage

What every file does: `AGENTS.md` in each folder.

### 3. Commit Changes

We follow [Conventional Commits](https://www.conventionalcommits.org/):

```bash
# Format: type(scope): description

# Examples:
git commit -m "feat(arbitrage): add new scanning algorithm"
git commit -m "fix(api): resolve rate limiting issue"
git commit -m "docs(readme): update installation instructions"
git commit -m "test(targets): add unit tests for target creation"
```

**Commit Types:**
- `feat`: New feature
- `fix`: Bug fix
- `docs`: Documentation changes
- `style`: Code style changes (formatting)
- `refactor`: Code refactoring
- `test`: Adding or updating tests
- `chore`: Maintenance tasks
- `perf`: Performance improvements
- `ci`: CI/CD changes

### 4. Push and Create PR

```bash
# Push to your fork
git push origin feature/your-feature-name

# Then create a Pull Request on GitHub
```

## Code Style

### Python Style Guide

We use **Ruff** for linting and formatting:

```bash
# Check code style
make lint

# Auto-fix issues
make fix

# Format code
make format

# Type checking
make check-types
```

### Style Rules

1. **Line Length**: Maximum 100 characters
2. **Imports**: At the top of the file; no tool sorts them (`ruff` checks `E` and `F` only)
3. **Type Hints**: Always use type annotations
4. **Docstrings**: Google style for all public functions
5. **Async**: Use `async/await` for I/O operations

### Example

```python
async def fetch_market_data(
    item_id: str,
    game: str = "csgo"
) -> dict[str, Any]:
    """
    Fetch market data for a specific item.

    Args:
        item_id: The item identifier
        game: Game name (default: csgo)

    Returns:
        Dictionary containing market data

    raises:
        APIError: If the API request fails

    Example:
        >>> data = await fetch_market_data("ak47-redline")
        >>> print(data["price"])
        10.50
    """
    async with aiohttp.ClientSession() as session:
        async with session.get(f"https://example.com/items/{item_id}") as response:
            response.raise_for_status()
            return await response.json()
```

## Testing

### Writing Tests

- **Location**: Place tests in `tests/` directory
- **Naming**: `test_<module_name>.py`
- **Structure**: Use AAA pattern (Arrange, Act, Assert)
- **Coverage**: Algom for 80%+ coverage

### Running Tests

```bash
# All tests
make test

# With coverage
make test-cov

# Specific module
make test-module MODULE=algo_pack

# Fast tests (skip slow ones)
make test-fast
```

### Test Example

```python
import pytest

from src.utils.units import cents_to_usd, usd_to_cents


@pytest.mark.parametrize("cents", [1, 86, 2000])
def test_cents_survive_conversion(cents):
    """A price in cents is the same after the conversion to dollars and back."""
    # Arrange
    usd = cents_to_usd(cents)

    # Act
    result = usd_to_cents(usd)

    # Assert
    assert result == cents
```

## Pull Request Process

### Before Submitting

1. **Run all checks**:
   ```bash
   make check  # lint + types + format
   make test-cov  # tests with coverage
   ```

2. **Update documentation**:
   - Add docstrings to new functions
   - Update relevant docs in `docs/`
   - Update CHANGELOG.md if significant

3. **Self-review**:
   - Read your own code
   - Check for TODO comments
   - Ensure no debug statements

### PR Checklist

- [ ] Code follows project style
- [ ] All tests pass
- [ ] New tests added for new functionality
- [ ] Documentation updated
- [ ] CHANGELOG.md updated (for significant changes)
- [ ] No merge conflicts
- [ ] Meaningful commit messages

### PR Description

There is no PR template. Describe:

- Description of changes
- Type of change (bug fix, feature, etc.)
- Related issues
- Testing performed
- Breaking changes (if any)

### Review Process

1. **Automated Checks**: CI/CD will run tests and linting
2. **Code Review**: Maintainer will review your code
3. **Feedback**: Address any requested changes
4. **Approval**: Once approved, your PR will be merged

## Reporting Bugs

### Before Reporting

1. **Check existing issues**: Search for similar bugs
2. **Try latest version**: Update to the latest `test/intramarket-audit` branch
3. **Reproduce**: Ensure the bug is reproducible

### Bug Report Template

Create a Bug Report in GitHub Issues including:

- Clear description
- Steps to reproduce
- Expected vs actual behavior
- Environment details (Python version, OS, etc.)
- Relevant logs

## Suggesting Features

### Feature Request Template

Create a Feature Request in GitHub Issues including:

- Problem statement
- Proposed solution
- Alternatives considered
- Use case description

## Development Tips

### Useful Commands

```bash
# See all Available commands
make help

# Quick code check (no tests)
make check

# Full QA (everything)
make qa

# Clean temporary files
make clean

# Update dependencies
make update-deps
```

### VSCode Setup

Recommended extensions:

- Python
- Pylance
- Ruff
- GitLens
- Error Lens

Recommended settings (`.vscode/settings.json`):

```json
{
  "python.linting.enabled": true,
  "python.linting.ruffEnabled": true,
  "python.formatting.provider": "none",
  "[python]": {
    "editor.formatOnSave": true,
    "editor.codeActionsOnSave": {
      "source.organizeImports": true
    }
  }
}
```

### Debugging

```bash
# Run with debug mode
LOG_LEVEL=DEBUG python -m src

# DRY_RUN mode (no real trades)
DRY_RUN=true python -m src
```

## Questions?

- 💬 [GitHub Discussions](https://github.com/Dykij/Dmarket_bot/discussions)
- 📚 [Documentation](./docs/)
- 🐛 [Issue Tracker](https://github.com/Dykij/Dmarket_bot/issues)

## License

By contributing, you agree that your contributions will be licensed under the same license as the project.

---

**Thank you for contributing!** 🚀


---
🦅 *DMarket Quantitative Engine | v16.2 | January 2027*