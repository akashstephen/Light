# Contributing to Light

Thank you for your interest in contributing to Light!

## License

By contributing to this project, you agree that your contributions will be
licensed under the Apache License, Version 2.0. See [LICENSE](LICENSE) for
the full license text.

## Developer Certificate of Origin (DCO)

By submitting a pull request, you certify that:

- (a) The contribution was created in whole or in part by you and you have the
      right to submit it under the Apache License, Version 2.0; or
- (b) The contribution is based upon previous work that, to the best of your
      knowledge, is covered under an appropriate open source license and you
      have the right under that license to submit that work with modifications,
      whether created in whole or in part by you; or
- (c) The contribution was provided directly to you by some other person who
      certified (a), (b) or (c) and you have not modified it; or
- (d) You understand and agree that this project and the contribution are
      public and that a record of the contribution (including all personal
      information you submit with it) is maintained indefinitely and may be
      redistributed consistent with this project or the open source license(s)
      involved.

## How to Contribute

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Run the test suite: `uv run pytest`
5. Run linting: `uv run ruff check src/ tests/`
6. Run type checking: `uv run mypy src/`
7. Submit a pull request

## Code Style

- Python 3.11+ with strict type hints
- Follow existing patterns in the codebase
- All shared types live in `src/light/core/types.py`
- All interfaces are Protocols in `src/light/core/protocols.py`
- Use frozen dataclasses for value types
- Write tests for new functionality

## Questions?

Open an issue for discussion before large changes.
