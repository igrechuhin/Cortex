# Architecture

## Overview

An MCP client connects to Cortex and supplies a project root. The server
uses that root to find the project's Memory Bank, plans, and rules. The
[public interface](api/tools.md#current-published-mcp-surface-canonical)
separates resources from operations that can change the project.

## System Architecture

```mermaid
flowchart TD
    A["Editor or coding assistant"] -->|MCP| B["Cortex server"]
    B --> C["Resources and setup prompts"]
    B --> D["Tools"]
    C --> E["Project managers"]
    D --> E
    D --> F["Workflow and quality checks"]
    E --> G["Shared Markdown files and settings"]
    F --> H["Local run history and results"]
    F --> I["Project test and lint tools"]
```

For example, `session()` returns an orientation brief. The assistant can
read `cortex://context` for project history, inspect eligibility with a
[preview](guides/workflows.md#preview-the-plan), and ask the team to
resolve an outstanding decision. Other sessions see shared files once those
changes reach their checkout. Local workflow history stays on the machine.

## Layered Architecture

### Layer 1: MCP Server (Entry Point)

**Files**: `main.py`, `server.py`

- Entry point for the MCP server
- Tool registration via `@mcp.tool()` decorators
- Transport: stdio (default), SSE, or streamable-HTTP (see Bridge Transport)
- Delegates all business logic to managers

### Bridge Transport (stdio vs HTTP/SSE)

The HTTP server listens on `127.0.0.1` by default. A valid
`CORTEX_MCP_TRANSPORT` overrides automatic selection. Setting only
`CORTEX_MCP_PORT` selects Streamable HTTP.

| Mode | How to select it | Default connection |
| --- | --- | --- |
| Standard I/O | Leave transport and port unset, or use `stdio` | stdin and stdout |
| Streamable HTTP | `streamable-http` | `http://127.0.0.1:8080/mcp` |
| Legacy Server-Sent Events | `sse` (deprecated) | `http://127.0.0.1:8080/sse` |
| Stdio bridge | `uv run --extra server cortex-bridge` | stdio to `http://127.0.0.1:8000/mcp` |

The bridge starts its own HTTP child. `CORTEX_MCP_PORT` changes the child
port and the default bridge URL. An explicit `CORTEX_BRIDGE_URL` overrides
the connection URL. If you change the host or endpoint, make sure the URL
matches the server. See [transport selection](../src/cortex/transport_config.py)
and [bridge startup](../src/cortex/bridge.py).

### Layer 2: Tool Modules

**Files**: `tools/` (many modules; see [API tools](api/tools.md))

See [API Tools Reference](api/tools.md) for the current published MCP surface and [Module Documentation](api/modules.md) for the module catalog. Naming rules: [naming conventions](architecture/naming-conventions.md).

### Layer 3: Manager Initialization

**Files**: `managers/initialization.py`, `managers/factory.py`, `core/manager_registry.py`

- Centralized manager lifecycle: `get_managers(project_root)` resolves root, then calls process-scoped `ManagerRegistry.get_managers()`; first call for a project root runs `initialize_managers()`.
- **Lazy loading**: Core managers (e.g. FileSystemManager, MetadataIndex, path resolver) are initialized eagerly; all other managers are wrapped in `LazyManager` and created on first access.
- Dependency injection: managers receive dependencies via constructors; built in `managers/factory.py` (e.g. `add_linking_managers`, `add_optimization_managers`).
- Type-safe access via `ManagersDict` (Pydantic model).

**Manager initialization flow:**

```text
Tool call with project_root
        ↓
get_managers(project_root)
        ↓
ManagerRegistry.get_managers(project_root)
        ↓
  [cache miss?] → initialize_managers(project_root)
        ↓
  _init_core_managers() [eager]
        ↓
  add_*_managers() → LazyManager wrappers for non-core
        ↓
  cache result → return ManagersDict
        ↓
Tool accesses managers["fs"] or managers["context_optimizer"]
        ↓
  LazyManager: on first access → build real instance, replace in dict
```

### Layer 4: Business Logic

Each manager/service module has a single responsibility, organized by historical phase. See [Module Documentation](api/modules.md) for the full module catalog.

### Layer 5: Storage

Share the core documents in `.cortex/memory-bank/`, plans in
`.cortex/plans/`, and reviewed project settings in `.cortex/config/`.
Git tracks the Synapse submodule reference when the project uses Synapse.

Keep runtime state local. In this repository the
[ignore rules](../.gitignore) cover the session directory, caches, version
snapshots, experience store, machine context, and activity log.

### Synapse Integration Architecture

**Synapse** is the shared rules-and-prompts repository integrated as a Git submodule under `.cortex/synapse/`. It provides prompts, rules, agents, and scripts used by the commit pipeline, do workflow, and quality gates.

The rules manager indexes shared rules. Read `cortex://rules` for the
current selection and `cortex://structure` for resolved paths. The
[`setup_synapse` prompt](prompts/setup-synapse.md) guides installation.
Set `CORTEX_SKIP_SYNAPSE_UPDATE=1` to skip the automatic startup update.

### Health Check and Monitoring Architecture

- `cortex://health/connection` reports server and connection status.
- `cortex://structure` reports project paths and layout.
- `cortex://validation` reports documentation consistency.
- `pipeline_handoff(operation="diagnose")` reports workflow readiness.

## Design Patterns

### Dependency Injection

All managers receive dependencies via constructor:

```python
class FileSystemManager:
    def __init__(self, project_root: Path):
        self.project_root = project_root
```

Managers are initialized in `managers/initialization.py` and stored in a `ManagersDict` (see `managers/types.py`); `get_managers()` caches it per project root via `core/manager_registry.py`.

### Protocol-Based Abstractions

PEP 544 structural subtyping for loose coupling:

```python
# protocols.py
class FileSystemProtocol(Protocol):
    async def read_file(self, path: str) -> str: ...
    async def write_file(self, path: str, content: str) -> None: ...

# Consumers depend on protocol, not concrete class
class TransclusionEngine:
    def __init__(self, fs: FileSystemProtocol): ...
```

### Async Throughout

All I/O operations are async using `aiofiles`:

```python
async with aiofiles.open(file_path, "r") as f:
    content = await f.read()
```

### Lazy Initialization

Managers are only initialized when first requested:

```python
async def get_managers(project_root: Path) -> ManagersDict:
    registry = get_process_registry()
    return ManagersDict.model_validate(await registry.get_managers(project_root))
```

### Caching

Multiple caching layers for performance:

- Token counts cached by content hash
- Transclusion results cached
- File content cached with TTL
- Relevance scores cached

## Data Flow

### Read Flow

```text
1. MCP Client sends request
   ↓
2. Tool handler receives request
   ↓
3. Get managers for project
   ↓
4. Read file via FileSystemManager
   ↓
5. Resolve transclusions via TransclusionEngine
   ↓
6. Return content to client
```

### Write Flow

```text
1. MCP Client sends write request
   ↓
2. Tool handler validates request
   ↓
3. FileSystemManager acquires lock
   ↓
4. Create version snapshot
   ↓
5. Write file atomically
   ↓
6. Update metadata index
   ↓
7. Release lock
   ↓
8. Return success to client
```

### Validation Flow

```text
1. MCP Client requests validation
   ↓
2. SchemaValidator checks structure
   ↓
3. DuplicationDetector finds duplicates
   ↓
4. LinkValidator checks links
   ↓
5. QualityMetrics calculates score
   ↓
6. Return validation report
```

### Optimization Flow

```text
1. MCP Client requests context optimization
   ↓
2. RelevanceScorer scores all files
   ↓
3. ContextOptimizer selects files within budget
   ↓
4. ProgressiveLoader loads selected files
   ↓
5. SummarizationEngine summarizes if needed
   ↓
6. Return optimized context
```

## Error Handling

### Exception Hierarchy

```text
Exception
└── MemoryBankError (base)
    ├── FileSystemError
    │   ├── FileNotFoundError
    │   ├── FileLockError
    │   └── FileConflictError
    ├── ValidationError
    │   ├── SchemaValidationError
    │   ├── LinkValidationError
    │   └── DuplicationError
    ├── OptimizationError
    │   ├── TokenBudgetExceededError
    │   └── RelevanceScoringError
    ├── RefactoringError
    │   ├── RefactoringExecutionError
    │   └── RollbackError
    └── MigrationError
```

### Logging

Structured logging with context:

```python
logger.info("File written", extra={
    "file_path": str(file_path),
    "size_bytes": len(content),
    "operation": "write"
})
```

### Standardized Responses

All tools return consistent JSON:

```python
# Success
{
    "status": "success",
    "data": {...},
    "metadata": {...}
}

# Error
{
    "status": "error",
    "error": "Error message",
    "error_type": "FileSystemError"
}
```

## Performance Considerations

### Storage and retrieval limits

- Token counting uses tiktoken. A fallback estimate of one token per four
  characters can underestimate code, non-English text, and emoji.
- `extract_key_sections` keeps selected sections verbatim and reports
  omissions. `compress_verbose` and `headers_only` can shorten individual
  sections or omit code. Check original documents for exact constraints.
- Historical reconstruction requires the reverse deltas for the requested
  version. Compaction can remove those deltas.
- BM25 scores depend on each query's candidate set. Compare results within
  one query. The ranking uses text matching and summarization heuristics.

### File Operations

- Atomic writes via temp files
- File locking to prevent conflicts

### Memory Management

- Stream large files with async generators
- Progressive loading with budget limits
- Summarization for token reduction

### Concurrency

- Async I/O throughout
- File locks for safe concurrent access

## Security

### Path Validation

All file paths validated against base directories:

```python
resolved = file_path.resolve()
if not resolved.is_relative_to(base_dir):
    raise SecurityError("Path traversal attempt")
```

### Input Validation

- Validate all external inputs
- Sanitize file paths
- Check file extensions

### File Locking

Prevent concurrent modifications:

```python
async with self._acquire_lock(file_path):
    # Critical section
    await self._write_file(file_path, content)
```

## Testing, Deployment, and Roadmap

See [local checks](development/contributing.md#local-checks), [launch options](getting-started.md#other-launch-options), and the [project roadmap](../.cortex/memory-bank/roadmap.md).

## References

- [MCP Protocol](https://modelcontextprotocol.io/)
- [FastMCP Documentation](https://github.com/jlowin/fastmcp)
- [Cline Memory Bank Pattern](https://docs.cline.bot/improving-your-prompting-skills/cline-memory-bank)
