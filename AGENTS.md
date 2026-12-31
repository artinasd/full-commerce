# Project scope

- Reuse this project for physical retail and digital goods stores serving the Iranian market.
- Zarinpal is sufficient for production checkout. Use it as the payment baseline for implementation and verification.
- International payment gateways and foreign fiat settlement, including USD and EUR, are outside the project scope.

## Ecommerce framework development

- Before changing the project, read [the architecture](docs/ecommerce-architecture.md), [the progress record](docs/ecommerce-progress.md), relevant module documentation and applicable nested instructions. For frontend work, follow `frontend/AGENTS.md` and the installed Next.js guides.
- Preserve HooshCard, other merchant profiles, public URLs, identifiers, payment history, order snapshots and access to purchased goods. Inspect both legacy and cart workflows before changing shared code.
- Deliver each feature end to end across schema, services, APIs, jobs, merchant controls and customer interfaces as applicable. Include real behavior, localized RTL layouts, validation and regression tests.
- Keep identity, theme, capabilities and integration secrets separate. Use typed merchant settings and enforce disabled capabilities on the server, in jobs and throughout the UI. Deploy one merchant per isolated stack.
- Include reviewed Alembic migrations for schema changes. Protect existing data and document upgrade, rollback and operational constraints. Keep all rial calculations exact and independently validate gateway limits.
- Run relevant lint, tests, migration checks, type checking, production builds and browser flows. Verify representative enabled and disabled configurations, mobile and desktop. Use disposable data for write tests.
- Update the progress record with implemented behavior, measured verification, limitations and the next phase. Update the architecture and operating guides when contracts change. Distinguish local simulations from live provider checks.
