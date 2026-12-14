"""Exercise connector file handling in the derived image with offline transports."""
import asyncio
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from gateway.config import GatewayConfig
from gateway.run import GatewayRunner
from plugins.platforms.mattermost.adapter import MattermostAdapter
from plugins.platforms.simplex.adapter import SimplexAdapter, _standalone_send
from plugins.platforms.slack.adapter import SlackAdapter


async def check_transcription(folder):
    runner = GatewayRunner.__new__(GatewayRunner)
    runner.config = GatewayConfig(stt_include_audio_path=False, stt_echo_transcripts=False)
    slack = SlackAdapter.__new__(SlackAdapter)
    voice = folder / 'voice.m4a'
    upload = folder / 'upload.m4a'
    voice.write_bytes(b'clip')
    upload.write_bytes(voice.read_bytes())
    source = SimpleNamespace(profile='default')

    async def cached(info, mime, path):
        slack._download_slack_file = AsyncMock(return_value=str(path))
        kind = slack._slack_file_kind(info, mime)
        _, media_type, _ = await slack._cache_slack_file(kind, info, 'unused', mime, 'team')
        assert media_type.startswith('audio/')
        return media_type

    mm = MattermostAdapter.__new__(MattermostAdapter)
    mm._base_url = 'https://unused.invalid'
    mm._auth_header = lambda: {}
    mm._api_get = AsyncMock(return_value={'name': 'clip.m4a', 'mime_type': 'audio/mp4'})
    mm._session = MagicMock()
    mm._session.get.return_value.__aenter__.return_value = MagicMock(status=200)
    with patch('gateway.platforms.base.read_httpx_body_with_limit', return_value=b'clip'), \
         patch('gateway.platforms.base.cache_audio_from_bytes_async', return_value=str(upload)):
        paths, types = await mm._download_attachments(['id'])
    assert paths == [str(upload)] and types[0].startswith('audio/')
    regular = await cached({'name': 'song.m4a'}, 'audio/mp4', upload)
    memo = await cached({'subtype': 'slack_audio'}, 'audio/mp4', voice)
    video = await cached({'name': 'audio_message.mp4'}, 'video/mp4', voice)
    for mime, path in ((types[0], upload), (regular, upload), (memo, voice), (video, voice)):
        event = SimpleNamespace(source=source, text='caption', media_urls=[str(path)], media_types=[mime])
        with patch('speech.transcription.transcriber.transcribe_audio',
                   return_value={'success': True, 'transcript': 'speech'}):
            text = await runner._enrich_inbound_voice(event, source, event.text, event.media_urls)
        assert 'speech' in text and 'caption' in text and (str(path) in text) == (path == upload), text
    for order in ([(voice, memo), (upload, regular)], [(upload, types[0]), (voice, memo)]):
        event = SimpleNamespace(source=source, text='', media_urls=[str(p) for p, _ in order],
                                media_types=[m for _, m in order])
        with patch('speech.transcription.transcriber.transcribe_audio',
                   return_value={'success': True, 'transcript': 'speech'}) as stt:
            text, transcripts = await runner._transcribe_pending_audio_event_once(event)
        assert transcripts == ['speech'] and stt.call_count == 1
        assert text.count(str(upload)) == 1 and str(voice) not in text, text


async def check_simplex(folder):
    adapter = SimplexAdapter.__new__(SimplexAdapter)
    shared = Path('/mnt/simplex-files')
    adapter.files_folder = str(shared)
    adapter._is_sender_authorized = lambda sender, kind, chat: sender == '42'
    def direct(sender):
        return {'chatInfo': {'type': 'direct', 'contact': {'contactId': sender}}}

    adapter._send_command = AsyncMock(return_value={'type': 'newChatItems'})
    for method, suffix, kind in ((adapter.send_voice, '.ogg', 'voice'),
                                 (adapter.send_document, '.txt', 'file'),
                                 (adapter.send_video, '.mp4', 'file')):
        original = folder / ('original' + suffix)
        original.write_bytes(b'attachment')
        result = await method('42', str(original), caption='caption')
        assert result.success, result.error
        original.unlink()
        command = adapter._send_command.await_args.args[0]
        item, = json.loads(command.split(' json ')[1])
        assert item['msgContent']['type'] == kind and item['msgContent']['text'] == 'caption'
        name = item['fileSource']['filePath']
        assert name == Path(name).name and name.endswith(suffix) and str(folder) not in command
        staged = shared / name
        assert staged.read_bytes() == b'attachment'
        completed = {'fileSource': {'filePath': name}, 'fileStatus': {'type': 'rcvComplete'}}
        with patch('plugins.platforms.simplex.adapter._cache_transfer') as cache:
            assert await adapter._resolve_chat_attachment(direct(43), completed) == ([], [], [])
            cache.assert_not_called()
        paths, types, _ = await adapter._resolve_chat_attachment(direct(42), completed)
        assert Path(paths[0]).parent != shared and Path(paths[0]).read_bytes() == staged.read_bytes()
        if kind == 'voice':
            assert types[0].startswith('audio/')
    original.write_bytes(b'file')
    adapter._send_command.return_value = {'type': 'chatCmdError'}
    assert not (await adapter.send_document('42', str(original))).success
    assert 'error' in await _standalone_send(None, '42', 'caption', media_files=[str(original)])
    (shared / 'link').symlink_to(original)
    adapter.build_source = MagicMock()
    adapter._enqueue_text_event = MagicMock()
    for bad in ('../outside', str(original), 'link', 'missing'):
        await adapter._handle_chat_item({
            **direct(42),
            'chatItem': {'content': {'type': 'rcvMsgContent', 'msgContent': {'type': 'file', 'text': 'caption'}},
                         'file': {'fileSource': {'filePath': bad}}},
        })
        event = adapter._enqueue_text_event.call_args.args[0]
        assert not event.media_urls and 'caption' in event.text and 'unavailable' in event.text
        adapter._enqueue_text_event.reset_mock()


with tempfile.TemporaryDirectory() as tmp:
    asyncio.run(check_transcription(Path(tmp)))
    asyncio.run(check_simplex(Path(tmp)))
