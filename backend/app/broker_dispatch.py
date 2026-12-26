"""Route broker calls to the account selected by the broker ContextVar.

Keeps `import broker_dispatch as broker` a drop-in for the previous
`import practice_broker as broker` in the shared execution pipeline.
"""

from . import execution_config, practice_broker


def _module():
    if execution_config.broker() == 'capital':
        from . import capital_exec_broker
        return capital_exec_broker
    return practice_broker


def __getattr__(name):
    return getattr(_module(), name)
