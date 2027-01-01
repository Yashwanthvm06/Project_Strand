"""
🧬 Strand DNA — Project Auto-Scanner
Scans a project directory to auto-detect tech stack, frameworks,
databases, tools, dependencies, and directory structure.
"""

import json
import os
from pathlib import Path
from typing import Dict, List, Optional


class ProjectScanner:
    """Scans a project directory with os.scandir() to minimize RAM allocations."""

    __slots__ = ("root",)

    # ── Indicator files → what they tell us ──────────────────────────

    STACK_INDICATORS = {
        "package.json":          {"type": "javascript/node", "pm": "npm"},
        "package-lock.json":     {"pm": "npm"},
        "yarn.lock":             {"pm": "yarn"},
        "pnpm-lock.yaml":        {"pm": "pnpm"},
        "bun.lockb":             {"pm": "bun"},
        "requirements.txt":      {"type": "python", "pm": "pip"},
        "pyproject.toml":        {"type": "python", "pm": "pip/poetry"},
        "Pipfile":               {"type": "python", "pm": "pipenv"},
        "setup.py":              {"type": "python", "pm": "setuptools"},
        "go.mod":                {"type": "go", "pm": "go modules"},
        "go.sum":                {"type": "go"},
        "Cargo.toml":            {"type": "rust", "pm": "cargo"},
        "Cargo.lock":            {"type": "rust"},
        "pom.xml":               {"type": "java", "pm": "maven"},
        "build.gradle":          {"type": "java/kotlin", "pm": "gradle"},
        "build.gradle.kts":      {"type": "kotlin", "pm": "gradle"},
        "Gemfile":               {"type": "ruby", "pm": "bundler"},
        "Gemfile.lock":          {"type": "ruby"},
        "composer.json":         {"type": "php", "pm": "composer"},
        "pubspec.yaml":          {"type": "dart/flutter", "pm": "pub"},
        "mix.exs":               {"type": "elixir", "pm": "mix"},
        "Makefile":              {"tool": "make"},
        "CMakeLists.txt":        {"tool": "cmake", "type": "c/c++"},
        "Dockerfile":            {"tool": "docker"},
        "docker-compose.yml":    {"tool": "docker-compose"},
        "docker-compose.yaml":   {"tool": "docker-compose"},
        "Jenkinsfile":           {"tool": "jenkins"},
        ".github":               {"tool": "github-actions"},
        ".gitlab-ci.yml":        {"tool": "gitlab-ci"},
        "tsconfig.json":         {"language": "typescript"},
        "jsconfig.json":         {"language": "javascript"},
        "next.config.js":        {"framework": "Next.js"},
        "next.config.mjs":       {"framework": "Next.js"},
        "next.config.ts":        {"framework": "Next.js"},
        "nuxt.config.ts":        {"framework": "Nuxt"},
        "nuxt.config.js":        {"framework": "Nuxt"},
        "vite.config.ts":        {"framework": "Vite"},
        "vite.config.js":        {"framework": "Vite"},
        "angular.json":          {"framework": "Angular"},
        "svelte.config.js":      {"framework": "SvelteKit"},
        "astro.config.mjs":      {"framework": "Astro"},
        "remix.config.js":       {"framework": "Remix"},
        "gatsby-config.js":      {"framework": "Gatsby"},
        "tailwind.config.js":    {"tool": "Tailwind CSS"},
        "tailwind.config.ts":    {"tool": "Tailwind CSS"},
        "postcss.config.js":     {"tool": "PostCSS"},
        "webpack.config.js":     {"tool": "Webpack"},
        "rollup.config.js":      {"tool": "Rollup"},
        "esbuild.config.js":     {"tool": "esbuild"},
        "jest.config.js":        {"tool": "Jest"},
        "jest.config.ts":        {"tool": "Jest"},
        "vitest.config.ts":      {"tool": "Vitest"},
        "pytest.ini":            {"tool": "pytest"},
        "setup.cfg":             {"tool": "setuptools"},
        ".eslintrc.js":          {"tool": "ESLint"},
        ".eslintrc.json":        {"tool": "ESLint"},
        "eslint.config.js":      {"tool": "ESLint"},
        ".prettierrc":           {"tool": "Prettier"},
        "manage.py":             {"framework": "Django"},
        "app.py":                {"entry": "python"},
        "main.py":               {"entry": "python"},
        "index.js":              {"entry": "node"},
        "index.ts":              {"entry": "node"},
        "server.js":             {"entry": "node"},
        "server.ts":             {"entry": "node"},
        ".env":                  {"config": "environment"},
        ".env.example":          {"config": "environment"},
        ".env.local":            {"config": "environment"},
    }

    # ── Framework detection from dependencies ────────────────────────

    FRAMEWORK_DEPS = {
        "react": "React",
        "react-dom": "React",
        "vue": "Vue.js",
        "@angular/core": "Angular",
        "express": "Express.js",
        "fastapi": "FastAPI",
        "flask": "Flask",
        "django": "Django",
        "next": "Next.js",
        "svelte": "Svelte",
        "fastify": "Fastify",
        "@nestjs/core": "NestJS",
        "hono": "Hono",
        "koa": "Koa",
        "spring-boot": "Spring Boot",
        "rails": "Ruby on Rails",
        "laravel": "Laravel",
        "gin-gonic/gin": "Gin",
        "actix-web": "Actix Web",
        "rocket": "Rocket",
        "fiber": "Fiber",
        "nuxt": "Nuxt",
        "remix": "Remix",
        "gatsby": "Gatsby",
        "astro": "Astro",
        "solid-js": "SolidJS",
        "preact": "Preact",
        "lit": "Lit",
        "htmx": "HTMX",
        "alpine": "Alpine.js",
        "electron": "Electron",
        "tauri": "Tauri",
        "react-native": "React Native",
        "expo": "Expo",
        "flutter": "Flutter",
        "socket.io": "Socket.IO",
        "graphql": "GraphQL",
        "@apollo/server": "Apollo GraphQL",
        "trpc": "tRPC",
        "@trpc/server": "tRPC",
    }

    # ── Database detection from dependencies ─────────────────────────

    DB_INDICATORS = {
        "mongodb": "MongoDB",
        "mongoose": "MongoDB",
        "pg": "PostgreSQL",
        "postgres": "PostgreSQL",
        "mysql": "MySQL",
        "mysql2": "MySQL",
        "sqlite3": "SQLite",
        "better-sqlite3": "SQLite",
        "redis": "Redis",
        "ioredis": "Redis",
        "prisma": "Prisma ORM",
        "@prisma/client": "Prisma ORM",
        "sequelize": "Sequelize ORM",
        "typeorm": "TypeORM",
        "sqlalchemy": "SQLAlchemy",
        "drizzle-orm": "Drizzle ORM",
        "knex": "Knex.js",
        "objection": "Objection.js",
        "psycopg2": "PostgreSQL",
        "psycopg2-binary": "PostgreSQL",
        "psycopg": "PostgreSQL",
        "asyncpg": "PostgreSQL",
        "aiosqlite": "SQLite",
        "mariadb": "MySQL",
        "pymongo": "MongoDB",
        "motor": "MongoDB",
        "mongoengine": "MongoDB",
        "beanie": "MongoDB",
        "tortoise-orm": "Tortoise ORM",
        "peewee": "Peewee ORM",
        "supabase": "Supabase",
        "@supabase/supabase-js": "Supabase",
        "firebase": "Firebase",
        "firebase-admin": "Firebase",
        "dynamodb": "DynamoDB",
        "cassandra-driver": "Cassandra",
        "neo4j": "Neo4j",
    }

    TOOL_DEPS = {
        "tailwindcss": "Tailwind CSS",
        "bootstrap": "Bootstrap",
        "bulma": "Bulma",
        "jest": "Jest",
        "vitest": "Vitest",
        "mocha": "Mocha",
        "pytest": "Pytest",
        "playwright": "Playwright",
        "cypress": "Cypress",
        "eslint": "ESLint",
        "prettier": "Prettier",
        "webpack": "Webpack",
        "vite": "Vite",
    }

    # ── Directories to always skip ───────────────────────────────────

    SKIP_DIRS = {
        ".git", "node_modules", "__pycache__", ".strand", ".venv", "venv",
        "env", ".env", "dist", "build", ".next", ".nuxt", "target", "out",
        ".idea", ".vscode", "coverage", ".cache", ".turbo", ".parcel-cache",
        ".svelte-kit", ".output", "vendor", "tmp", "temp", ".tox",
        "htmlcov", ".mypy_cache", ".pytest_cache", ".ruff_cache",
        "eggs", "*.egg-info", "bower_components",
    }

    def __init__(self, project_root: str):
        self.root = Path(project_root)

    def scan(self) -> dict:
        """
        Perform a full project scan.

        Returns:
            Dict with languages, frameworks, databases, tools,
            package_managers, dependencies, directory_structure,
            key_files, and entry_points.
        """
        result = {
            "languages": [],
            "frameworks": [],
            "databases": [],
            "tools": [],
            "package_managers": [],
            "dependencies": {},
            "directory_structure": {},
            "key_files": [],
            "entry_points": [],
        }

        self._scan_indicators(result)
        self._scan_node_dependencies(result)
        self._scan_python_dependencies(result)
        self._scan_source_extensions(result)
        result["directory_structure"] = self._scan_directory_structure()
        result["key_files"] = self._find_key_files()

        # De-duplicate all list fields
        for key in ["languages", "frameworks", "databases", "tools", "package_managers"]:
            result[key] = sorted(set(result[key]))

        return result

    # ── Indicator file scanning ──────────────────────────────────────

    def _scan_indicators(self, result: dict):
        """Check for known indicator files in the project root."""
        try:
            root_items = {item.name for item in self.root.iterdir()}
        except PermissionError:
            return

        for filename, info in self.STACK_INDICATORS.items():
            if filename in root_items:
                if "type" in info:
                    result["languages"].append(info["type"])
                if "pm" in info:
                    result["package_managers"].append(info["pm"])
                if "framework" in info:
                    result["frameworks"].append(info["framework"])
                if "tool" in info:
                    result["tools"].append(info["tool"])
                if "language" in info:
                    result["languages"].append(info["language"])
                if "entry" in info:
                    result["entry_points"].append(filename)

        # Check for prisma
        prisma_dir = self.root / "prisma"
        if prisma_dir.exists() and (prisma_dir / "schema.prisma").exists():
            result["databases"].append("Prisma ORM")
            result["key_files"].append("prisma/schema.prisma")

    _EXT_TO_LANG = {
        ".py": "python",
        ".java": "java",
        ".go": "go",
        ".rs": "rust",
        ".ts": "typescript",
        ".tsx": "typescript",
        ".cs": "csharp",
        ".rb": "ruby",
        ".kt": "kotlin",
    }

    def _scan_source_extensions(self, result: dict, max_files: int = 300) -> None:
        """Detect languages from source file extensions when build manifests are omitted."""
        stack = [self.root]
        scanned = 0
        while stack and scanned < max_files:
            curr = stack.pop()
            try:
                with os.scandir(curr) as it:
                    entries = list(it)
            except OSError:
                continue
            for entry in entries:
                name = entry.name
                if name.startswith(".") or name in self.SKIP_DIRS or name.endswith(".egg-info"):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    stack.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    scanned += 1
                    ext = Path(name).suffix.lower()
                    lang = self._EXT_TO_LANG.get(ext)
                    if lang:
                        result["languages"].append(lang)
                    if scanned >= max_files:
                        break

    # ── Dependency scanning ──────────────────────────────────────────

    def _scan_node_dependencies(self, result: dict):
        """Parse package.json for Node.js dependencies."""
        pkg_json = self.root / "package.json"
        if not pkg_json.exists():
            return

        try:
            with open(pkg_json, "r", encoding="utf-8") as f:
                pkg = json.load(f)
        except (json.JSONDecodeError, IOError):
            return

        all_deps = {}
        all_deps.update(pkg.get("dependencies", {}))
        all_deps.update(pkg.get("devDependencies", {}))
        result["dependencies"]["node"] = sorted(all_deps.keys())

        for dep_name in all_deps:
            dep_lower = dep_name.lower()
            if dep_lower == "typescript":
                result["languages"].append("typescript")
            if dep_lower in self.FRAMEWORK_DEPS:
                result["frameworks"].append(self.FRAMEWORK_DEPS[dep_lower])
            if dep_lower in self.DB_INDICATORS:
                result["databases"].append(self.DB_INDICATORS[dep_lower])
            if dep_lower in self.TOOL_DEPS:
                result["tools"].append(self.TOOL_DEPS[dep_lower])

        # Detect project metadata
        if pkg.get("name"):
            result["_project_name_hint"] = pkg["name"]

    def _scan_python_dependencies(self, result: dict):
        """Parse requirements.txt for Python dependencies."""
        req_txt = self.root / "requirements.txt"
        if not req_txt.exists():
            return

        try:
            with open(req_txt, "r", encoding="utf-8-sig") as f:
                raw_deps = []
                for line in f:
                    line = line.split("#", 1)[0].split(";", 1)[0].strip()
                    if line and not line.startswith("-"):
                        # Strip version specifiers
                        dep = line.split("==")[0].split(">=")[0].split("<=")[0]
                        dep = dep.split("~=")[0].split("!=")[0].split("[")[0].strip()
                        if dep:
                            raw_deps.append(dep)
                result["dependencies"]["python"] = sorted(raw_deps)

                for dep in raw_deps:
                    dep_lower = dep.lower()
                    for key, framework in self.FRAMEWORK_DEPS.items():
                        if key == dep_lower:
                            result["frameworks"].append(framework)
                    for key, db in self.DB_INDICATORS.items():
                        if key == dep_lower:
                            result["databases"].append(db)
                    for key, tool in self.TOOL_DEPS.items():
                        if key == dep_lower:
                            result["tools"].append(tool)
        except IOError:
            pass

    # ── Directory structure ──────────────────────────────────────────

    def _scan_directory_structure(self, max_depth: int = 2) -> dict:
        """Build a bounded tree representation using os.scandir() (low RAM)."""
        return self._build_tree(str(self.root), depth=0, max_depth=max_depth)

    def _build_tree(self, path: str, depth: int, max_depth: int) -> dict:
        """Iteratively scan up to 25 entries per directory without Path allocations."""
        if depth >= max_depth:
            return {"...": "max_depth"}

        tree = {}
        try:
            with os.scandir(path) as entries:
                items = sorted(entries, key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower()))
        except (PermissionError, OSError):
            return {"!": "permission_denied"}

        count = 0
        for entry in items:
            name = entry.name
            if name.startswith(".") and name not in (".env.example",):
                if name == ".github":
                    tree[".github/"] = "CI"
                continue
            if name in self.SKIP_DIRS or name.endswith(".egg-info"):
                continue
            if count >= 25:
                tree["..."] = "more"
                break

            if entry.is_dir(follow_symlinks=False):
                tree[f"{name}/"] = self._build_tree(entry.path, depth + 1, max_depth)
            else:
                tree[name] = None
            count += 1

        return tree

    # ── Key file detection ───────────────────────────────────────────

    def _find_key_files(self) -> List[str]:
        """Identify important project files."""
        key_patterns = [
            "README.md", "README.rst", "README.txt", "README",
            "LICENSE", "LICENSE.md", "CHANGELOG.md", "CONTRIBUTING.md",
            ".gitignore", ".dockerignore",
            "Makefile", "Dockerfile", "docker-compose.yml", "docker-compose.yaml",
            ".env.example", ".env.sample",
            "package.json", "requirements.txt", "pyproject.toml",
            "tsconfig.json", "next.config.js", "next.config.mjs", "next.config.ts",
            "vite.config.ts", "vite.config.js",
        ]
        found = []
        for pattern in key_patterns:
            if (self.root / pattern).exists():
                found.append(pattern)
        return found
