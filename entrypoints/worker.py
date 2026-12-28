import asyncio

import mistralai.workflows as workflows

from workflows.hn_opensource import HnOpensourceBot


async def main() -> None:
    workflow_classes = workflows.discover_all_workflows_in_package("workflows")
    await workflows.run_worker(workflow_classes)


if __name__ == "__main__":
    asyncio.run(main())
