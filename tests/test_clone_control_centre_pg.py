"""Dashboard refresh observes committed canonical writes, never cached JSON."""
import asyncio
import os
import uuid

import pytest

from agent.modules.clone.control_centre import CloneControlCentre
from agent.modules.clone.store import Clone, CloneStore
from agent.modules.clone.manager import CloneManager
from agent.modules.clone.revisions import RevisionConflict
from agent.platform.db import Database
from agent.platform.secrets import SecretBox
from test_atomic_clones import KEY
from test_clone import build, TOKEN_A, TOKEN_B, MEMBER
from test_clone_control_centre import private_query

pytestmark = pytest.mark.skipif(not os.environ.get('AGENT_TEST_DATABASE_URL'), reason='Database required')


def test_dashboard_reads_two_durable_configurations_after_concurrent_writes_and_deletion(tmp_path):
    async def scenario():
        scope = 'dashboard:' + uuid.uuid4().hex
        dbs = [Database(os.environ['AGENT_TEST_DATABASE_URL'], scope=scope) for _ in range(2)]
        try:
            for db in dbs:
                assert await db.connect()
            ctx, _, _ = build(tmp_path / 'ctx')
            stores = [CloneStore(tmp_path / str(i), db=db, box=SecretBox(KEY)) for i, db in enumerate(dbs)]
            managers = [CloneManager(ctx.settings, store) for store in stores]
            centre = CloneControlCentre(ctx, managers[1])
            await stores[0].aadd(Clone(111111111, MEMBER, TOKEN_A, name='A', selected_plugins=('encoder',), storage_channel=-100111), owner_limit=3, total_limit=5)
            await stores[0].aadd(Clone(222222222, MEMBER, TOKEN_B, name='B', selected_plugins=('postmaker',), storage_channel=-100222), owner_limit=3, total_limit=5)
            await stores[1].aall()
            async def change(index):
                return await managers[index].configuration.write(111111111, actor_id=MEMBER,
                    expected_revision=1, request_id=f'dashboard{index}', changes={'log_channel': -100333-index})
            results = await asyncio.gather(change(0), change(1), return_exceptions=True)
            assert sum(isinstance(result, RevisionConflict) for result in results) == 1
            for bot_id, own_channel, other_channel in ((111111111, '-100111', '-100222'), (222222222, '-100222', '-100111')):
                query = private_query(f'cc:{bot_id}:configuration')
                await centre.press(None, query, query.data.split(':', 1)[1])
                assert query.edits
                text = query.edits[-1][0]
                assert own_channel in text and other_channel not in text
                assert TOKEN_A not in text and TOKEN_B not in text
            assert (await managers[1].configuration.read(111111111))['desired_revision'] == 2
            assert (await managers[1].configuration.read(222222222))['desired_revision'] == 1
            # A second controller deletes after this dashboard cached the record.
            await stores[0].aremove(111111111)
            stale = private_query('cc:111111111:home')
            await centre.press(None, stale, '111111111:home')
            assert not stale.edits and stale.answers[-1][1]
            assert stores[1].get(111111111) is None
            # DB failure cannot silently render the remaining cached JSON record.
            await dbs[1].close()
            unavailable = private_query('cc:222222222:home')
            await centre.press(None, unavailable, '222222222:home')
            assert not unavailable.edits and unavailable.answers[-1][1]
        finally:
            for db in dbs:
                await db.close()
    asyncio.run(scenario())


def test_identity_editor_private_preview_confirm_and_stale_revision(tmp_path):
    from test_clone import FakeMessage
    async def scenario():
        db = Database(os.environ['AGENT_TEST_DATABASE_URL'], scope='identity-editor:' + uuid.uuid4().hex)
        assert await db.connect()
        try:
            ctx, _, _ = build(tmp_path / 'ctx')
            store = CloneStore(tmp_path, db=db, box=SecretBox(KEY))
            manager = CloneManager(ctx.settings, store)
            centre = CloneControlCentre(ctx, manager)
            await store.aadd(Clone(111111111, MEMBER, TOKEN_A, selected_plugins=('encoder',), factory_template='encoder_studio'), owner_limit=3, total_limit=5)
            generation = store.get(111111111).lifecycle_generation
            route = f'111111111:identity:welcome_text:1:{generation}'
            foreign = private_query('cc:' + route, 999)
            await centre.press(None, foreign, route)
            assert not centre.identity_drafts
            await centre.press(None, private_query('cc:' + route), route)
            draft = centre.identity_drafts[MEMBER]
            await centre.receive_identity(None, FakeMessage('x' * 1001))
            assert draft['value'] is None
            await centre.receive_identity(None, FakeMessage('<b>North</b>'))
            assert store.get(111111111).welcome_text == ''
            assert (await manager.configuration.read(111111111))['desired_revision'] == 1
            save = '111111111:identity_save:' + draft['nonce']
            await centre.press(None, private_query('cc:' + save, 999), save)
            assert (await manager.configuration.read(111111111))['desired_revision'] == 1
            await centre.press(None, private_query('cc:' + save), save)
            assert store.get(111111111).welcome_text == '<b>North</b>'
            assert (await manager.configuration.read(111111111))['desired_revision'] == 2
            assert MEMBER not in centre.identity_drafts
            # A different controller changes configuration after the editor opened.
            route = f'111111111:identity:name:2:{generation}'
            await centre.press(None, private_query('cc:' + route), route)
            draft = centre.identity_drafts[MEMBER]
            await centre.receive_identity(None, FakeMessage('Stale Name'))
            await manager.configuration.write(111111111, actor_id=MEMBER, expected_revision=2,
                request_id='other_controller', changes={'name': 'Committed elsewhere'})
            save = '111111111:identity_save:' + draft['nonce']
            await centre.press(None, private_query('cc:' + save), save)
            await store.aall()
            assert store.get(111111111).name == 'Committed elsewhere'
            assert (await manager.configuration.read(111111111))['desired_revision'] == 3
            assert TOKEN_A not in str(draft)
            # Expired/replaced drafts and navigation cannot save or capture later text.
            route = f'111111111:identity:about_text:3:{generation}'
            await centre.press(None, private_query('cc:' + route), route)
            draft = centre.identity_drafts[MEMBER]
            await centre.receive_identity(None, FakeMessage('Token ' + TOKEN_A))
            assert draft['value'] is None
            await centre.receive_identity(None, FakeMessage('About North'))
            draft['expires'] = 0
            save = '111111111:identity_save:' + draft['nonce']
            await centre.press(None, private_query('cc:' + save), save)
            assert (await manager.configuration.read(111111111))['desired_revision'] == 3
            await centre.press(None, private_query('cc:' + route), route)
            draft = centre.identity_drafts[MEMBER]
            cancel = '111111111:identity_cancel:' + draft['nonce']
            await centre.press(None, private_query('cc:' + cancel), cancel)
            assert MEMBER not in centre.identity_drafts
            await centre.press(None, private_query('cc:' + route), route)
            await centre.press(None, private_query('cc:111111111:home'), '111111111:home')
            assert MEMBER not in centre.identity_drafts
            assert not await centre.receive_identity(None, FakeMessage('Unrelated text'))
        finally:
            async with db._pool.acquire() as conn:
                await conn.execute('DELETE FROM agent_documents WHERE name LIKE $1', db.scope + ':%')
            await db.close()
    asyncio.run(scenario())


def test_feature_removal_requires_owner_preview_and_fenced_save(tmp_path):
    from types import SimpleNamespace
    from agent.platform.manifest import PluginRegistry
    from agent.modules.encoder import MANIFEST
    async def scenario():
        db = Database(os.environ['AGENT_TEST_DATABASE_URL'], scope='feature-remove:' + uuid.uuid4().hex)
        assert await db.connect()
        try:
            ctx, _, _ = build(tmp_path / 'ctx')
            store = CloneStore(tmp_path, db=db, box=SecretBox(KEY))
            manager = CloneManager(ctx.settings, store)
            centre = CloneControlCentre(ctx, manager)
            await store.aadd(Clone(111111111, MEMBER, TOKEN_A, selected_plugins=('encoder',), factory_template='encoder_studio'), owner_limit=3, total_limit=5)
            generation = store.get(111111111).lifecycle_generation
            registry = PluginRegistry()
            async def handler(*args):
                pass
            registry.register(MANIFEST, {c: handler for c in MANIFEST.commands})
            manager._running[111111111] = (SimpleNamespace(registry=registry), SimpleNamespace(is_connected=True), '')
            route = f'111111111:feature_remove:encoder:1:{generation}'
            preview = private_query('cc:' + route)
            await centre.press(None, preview, route)
            assert preview.edits and 'No change saved' in preview.edits[-1][0]
            assert store.get(111111111).selected_plugins == ('encoder',)
            save = route.replace(':feature_remove:', ':feature_save:')
            await centre.press(None, private_query('cc:' + save, 999), save)
            assert (await manager.configuration.read(111111111))['desired_revision'] == 1
            await centre.press(None, private_query('cc:' + save), save)
            assert store.get(111111111).selected_plugins == ()
            assert store.get(111111111).profile == 'tiny'
            assert (await manager.configuration.read(111111111))['desired_revision'] == 2
            assert (await manager.configuration.read(111111111))['applied_revision'] == 0
            assert manager.settings_for(store.get(111111111)).plugins == ()
            # Mandatory group core can never be removed using a forged callback.
            forged = f'111111111:feature_save:moderation:2:{generation}'
            await centre.press(None, private_query('cc:' + forged), forged)
            assert (await manager.configuration.read(111111111))['desired_revision'] == 2
            await centre.press(None, private_query('cc:' + save), save)
            assert (await manager.configuration.read(111111111))['desired_revision'] == 2
        finally:
            async with db._pool.acquire() as conn:
                await conn.execute('DELETE FROM agent_documents WHERE name LIKE $1', db.scope + ':%')
            await db.close()
    asyncio.run(scenario())
