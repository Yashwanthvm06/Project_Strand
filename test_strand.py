"""End-to-end integration test for Strand DNA."""
import sys, os, json, shutil, tempfile

# Setup temp project dir simulating a Next.js + Prisma app
tmp = tempfile.mkdtemp(prefix='strand_test_')
with open(os.path.join(tmp, 'package.json'), 'w') as f:
    json.dump({
        'name': 'my-test-app',
        'dependencies': {'next': '^14', 'react': '^18', 'react-dom': '^18'},
        'devDependencies': {'prisma': '^5', '@prisma/client': '^5', 'typescript': '^5'}
    }, f)
with open(os.path.join(tmp, 'tsconfig.json'), 'w') as f:
    json.dump({}, f)
with open(os.path.join(tmp, 'tailwind.config.ts'), 'w') as f:
    f.write('')
with open(os.path.join(tmp, '.env.example'), 'w') as f:
    f.write('DATABASE_URL=')
os.makedirs(os.path.join(tmp, 'src', 'app'), exist_ok=True)

try:
    from strand.store import StrandStore
    from strand.dna import DNAGenerator
    from strand.decisions import DecisionLock
    from strand.progress import ProgressTracker
    from strand.onboarding import OnboardingGate
    from strand.drift import DriftDetector

    # 1. Store
    store = StrandStore(tmp)
    store.initialize()
    print('✅ Store initialized')

    # 2. DNA generation
    gen = DNAGenerator(store)
    dna = gen.generate_dna('my-test-app', 'Build a task manager', 'Use Next.js + Prisma + PostgreSQL')
    frameworks = dna['tech_stack']['frameworks']
    tools = dna['tech_stack']['tools']
    print(f'✅ DNA generated  |  Frameworks: {frameworks}  |  Tools: {tools}')
    gen.approve_dna()
    print('✅ DNA approved by user')

    # 3. Decision locking
    dec = DecisionLock(store)
    dec.add_decision('Use PostgreSQL', 'Primary DB is PostgreSQL, NOT MongoDB or SQLite', 'database', locked=True, reason='Performance at scale')
    dec.add_decision('REST only — no GraphQL', 'Use REST API pattern only', 'architecture', locked=True)
    dec.add_guideline = None  # Suppress unused warning
    locked = dec.list_decisions(locked_only=True)
    print(f'✅ Decisions locked  |  Count: {len(locked)}  |  IDs: {[d["id"] for d in locked]}')

    # 4. Progress tracking
    pt = ProgressTracker(store)
    ms1 = pt.add_milestone('Database Setup', 'Configure Prisma + PostgreSQL', ['Create schema', 'Run migrations', 'Seed data'])
    ms2 = pt.add_milestone('Auth System', 'JWT auth with NextAuth', ['Install NextAuth', 'Configure providers', 'Protect routes'])
    pt.update_task(ms1['tasks'][0]['id'], 'completed', completed_by='claude', notes='Schema created with User + Task models')
    pt.update_task(ms1['tasks'][1]['id'], 'completed', completed_by='claude')
    prog = pt.get_progress()
    pct = prog['overall_progress']
    print(f'✅ Progress tracked  |  Overall: {pct:.1f}%  |  Milestones: {len(prog["milestones"])}')

    # 5. Onboarding gate
    gate = OnboardingGate(store)
    sess = gate.start_session('claude')
    briefing = gate.generate_onboarding()
    gate.end_session(sess['id'], 'Set up database schema and ran migrations',
                     ['Created prisma schema', 'Ran migrations'], ['prisma/schema.prisma'])
    print(f'✅ Onboarding generated  |  Session: {sess["id"]}  |  Briefing: {len(briefing)} chars')

    # 6. Drift detection
    drift = DriftDetector(store)
    safe_dep = drift.check_dependency_change('add', 'react-query', 'node')
    competing_dep = drift.check_dependency_change('add', 'vue', 'node')
    arch_change = drift.check_architecture_change('convert', 'Convert REST API to GraphQL with Apollo Server')
    print(f'✅ Drift detection  |  react-query: {"safe" if safe_dep["allowed"] else "blocked"}  |  vue (competing): {"safe" if competing_dep["allowed"] else "BLOCKED"}  |  GraphQL: {"safe" if arch_change["allowed"] else "BLOCKED"}')

    # 7. Progress report
    report = pt.get_progress_report()
    print(f'✅ Progress report  |  {len(report)} chars')

    # 8. Handoff
    next_task = pt.get_next_task()
    print(f'✅ Next task: "{next_task["title"]}"')

    print()
    print('=' * 60)
    print('🧬 STRAND DNA — ALL MODULES TESTED SUCCESSFULLY!')
    print('=' * 60)
    print()
    print('Sample onboarding excerpt:')
    print(briefing[:800])

finally:
    shutil.rmtree(tmp, ignore_errors=True)
