"""Offline audio delivery checks run by hermes_build.py inside the packaged image."""
import asyncio
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import AsyncMock, Mock, patch

import httpx
import openai

from gateway.config import Platform, PlatformConfig
from gateway.platforms.base import BasePlatformAdapter, build_auto_tts_output_path
from gateway.platforms.event import MessageEvent, MessageType
from gateway.run import GatewayRunner
from gateway.run_turn_runner import TurnRunner
from gateway.session import SessionSource
from plugins.platforms.google_chat import adapter as chat
from plugins.platforms.signal import adapter as signal_adapter
from speech.audio_container import sniff_container
from speech.synthesis import openai_compatible as speech
from tools import tts_tool


def audio_bytes(rate, codec, container):
    return subprocess.check_output([
        'ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', f'sine=sample_rate={rate}:duration=0.25',
        '-c:a', codec, '-f', container, 'pipe:1',
    ])


def probe(path):
    return subprocess.check_output([
        'ffprobe', '-v', 'error', '-show_entries', 'stream=codec_name,sample_rate',
        '-of', 'csv=p=0', path,
    ], text=True).strip()


mp3 = audio_bytes(22050, 'libmp3lame', 'mp3')
opus = audio_bytes(48000, 'libopus', 'ogg')
rate_error = (500, {'error': {'message': 'Opus only supports sample rates of 8000, 12000, 16000, 24000, and 48000.'}})
calls = []


def respond(request):
    fmt = json.loads(request.content)['response_format']
    calls.append((fmt, request.headers['x-idempotency-key']))
    if len(calls) <= len(errors):
        status, body = errors[len(calls) - 1]
        if isinstance(body, str):
            return httpx.Response(status, text=body)
        return httpx.Response(status, json=body)
    return httpx.Response(200, content=opus if fmt == 'opus' else mp3)


def synthesize(platform, *failures):
    global errors
    errors = failures
    calls.clear()
    result = json.loads(tts_tool._text_to_speech_single(
        'test', build_auto_tts_output_path(platform), provider='openai', tts_config={},
        command_provider_config=None, want_opus=tts_tool.wants_opus_voice(platform), instructions=None,
    ))
    assert result.get('success'), result
    return result['file_path']


def formats():
    return [fmt for fmt, key in calls]


# Intercept HTTP below the SDK so the tests exercise its retry policy and response hooks.
with patch.object(httpx.HTTPTransport, 'handle_request', side_effect=respond), \
     patch.object(speech, '_resolve_openai_audio_client_config', return_value=('test', 'https://mock.invalid/v1', False)), \
     patch('time.sleep'):
    assert probe(synthesize('telegram')) == 'opus,48000' and formats() == ['opus']
    for platform in ('telegram', 'matrix', 'whatsapp', 'signal'):
        ogg_path = synthesize(platform, rate_error)
        assert formats() == ['opus', 'mp3'] and calls[0][1] != calls[1][1], (platform, calls)
        assert probe(ogg_path) == 'opus,48000', platform

    with patch('gateway.platform_registry.registered_trait', return_value=True):
        synthesize('custom', (500, {'detail': 'Unsupported sample rate: 22050 Hz'}))
        assert formats() == ['opus', 'mp3'], calls

    for platform in ('bluebubbles', 'buzz', 'discord', 'line', 'mattermost', 'photon', 'relay',
                     'simplex', 'slack', 'teams', 'whatsapp_cloud', 'google_chat'):
        mp3_path = synthesize(platform)
        assert formats() == ['mp3'] and probe(mp3_path) == 'mp3,22050', (platform, calls)

    with patch.dict(os.environ, HERMES_SESSION_PLATFORM='signal'), \
         patch.object(tts_tool, '_load_tts_config', return_value={'provider': 'openai'}):
        speech_result = json.loads(tts_tool.text_to_speech_tool('test'))
    assert speech_result.get('success'), speech_result
    media, _ = BasePlatformAdapter.extract_media(speech_result['media_tag'])
    assert media == [(speech_result['file_path'], True)], media
    # 0019 smoke check: echoed MEDIA: without [[audio_as_voice]] still restores voice-note delivery.
    echoed_messages = [
        {'role': 'user', 'content': 'speak'},
        {'role': 'assistant', 'content': None,
         'tool_calls': [{'id': 'c1', 'function': {'name': 'text_to_speech', 'arguments': '{}'}}]},
        {'role': 'tool', 'tool_call_id': 'c1', 'name': 'text_to_speech', 'content': json.dumps(speech_result)},
    ]
    restored = TurnRunner.__new__(TurnRunner)._append_auto_media_tags(
        f"MEDIA:{speech_result['file_path']}", {'messages': echoed_messages}, [], set(),
    )
    restored_media, _ = BasePlatformAdapter.extract_media(restored)
    assert restored_media == [(speech_result['file_path'], True)], restored_media
    gw = GatewayRunner.__new__(GatewayRunner)
    gw._voice_mode = {'signal:group:test': 'all'}
    gw._session_states = {}
    gw._delivery_adapter_for = lambda _src: None
    gw._voice_key_for_source = lambda src: f'{src.platform.value}:{src.chat_id}'
    sig_src = SessionSource(platform=Platform.SIGNAL, chat_id='group:test', chat_type='group', user_id='+15550001111')
    sig_ev = MessageEvent(text='hi', message_type=MessageType.TEXT, source=sig_src)
    assert 'ON for all replies' in (gw._auto_tts_sidecar_note(sig_ev, sig_src, 'sig:smoke') or '')
    assert gw._auto_tts_sidecar_note(sig_ev, sig_src, 'sig:smoke') is None

    for rejection in ((500, 'Opus encoding failed'),
                      (500, 'Sample rate 44100 Hz is not supported'),
                      (400, {'error': {'code': 'unsupported_response_format', 'message': 'Invalid format'}}),
                      (422, {'errors': {'response_format': ['Unsupported value']}}),
                      (422, {'errors': [{'loc': ['body', 'response_format'], 'msg': 'unsupported'}]}),
                      (400, {'error': {'message': 'Unsupported response_format'}}),
                      (422, {'detail': [{'loc': ['body', 'response_format'], 'msg': 'unsupported'}]})):
        synthesize('telegram', rejection)
        assert formats() == ['opus', 'mp3'], calls

    transient = (500, {'error': {'message': 'Worker offline for model opus-reader'}})
    synthesize('telegram', transient, transient)
    assert formats() == ['opus'] * 3, calls
    synthesize('telegram', rate_error, rate_error)
    assert formats() == ['opus', 'mp3', 'mp3'], calls
    synthesize('slack', rate_error)
    assert formats() == ['mp3', 'mp3'], calls

    for status, body in ((422, {'detail': 'Invalid voice OpusReader'}),
                         (400, {'message': 'Invalid voice', 'input': {'response_format': 'opus'}}),
                         (500, {'message': 'timeout', 'input': 'Unsupported sample rate: 22050 Hz'})):
        calls.clear()
        errors = [(status, body)] * 3
        try:
            speech._generate_openai_tts('test', ogg_path, {})
        except openai.APIStatusError as exc:
            assert exc.status_code == status
        else:
            raise AssertionError((status, body, calls))
        assert formats() == ['opus'] * (3 if status == 500 else 1), calls

    with patch('gateway.platforms.base.transcode_to_ogg_opus', return_value=None):
        renamed = synthesize('telegram', rate_error)
        assert Path(renamed).suffix == '.mp3' and probe(renamed) == 'mp3,22050'


async def check_signal():
    adapter = signal_adapter.SignalAdapter(PlatformConfig(enabled=True, extra={
        'http_url': 'http://localhost:8080', 'account': '+15550001111',
    }))
    adapter._stop_typing_indicator = AsyncMock()
    adapter._rpc_send = AsyncMock(return_value=(None, None))
    for path, is_voice in media + [(mp3_path, True)]:
        result = await adapter.send_voice('group:test', path, is_voice=is_voice)
        assert result.success, result
        params = adapter._rpc_send.await_args.args[0]
        assert params['voiceNote'] is True
        voice_uri, = params['attachments']
        assert voice_uri.startswith('data:audio/mp4;base64,') and 'filename=' not in voice_uri, voice_uri[:80]
        raw_m4a = base64.b64decode(voice_uri.split(',', 1)[1])
        assert sniff_container(raw_m4a) == 'm4a', sniff_container(raw_m4a)
        with tempfile.NamedTemporaryFile(suffix='.m4a') as tmp_m4a:
            tmp_m4a.write(raw_m4a)
            tmp_m4a.flush()
            assert probe(tmp_m4a.name).startswith('aac,'), probe(tmp_m4a.name)


async def check_google_chat():
    adapter = chat.GoogleChatAdapter.__new__(chat.GoogleChatAdapter)
    adapter._last_sender_by_chat = {}
    adapter._last_inbound_thread = {}
    api = Mock()
    api.media().upload().execute.return_value = {'attachmentDataRef': {'attachmentUploadToken': 'test'}}
    api.spaces().messages().create().execute.return_value = {'name': 'test'}
    adapter._acquire_user_chat_api = AsyncMock(return_value=(api, 'test'))
    adapter._consume_typing_card_with_text = AsyncMock()
    for path, mime in ((mp3_path, 'audio/mpeg'), (ogg_path, 'audio/ogg')):
        with patch.object(chat, 'MediaFileUpload') as upload:
            result = await adapter.play_tts('spaces/test', path)
            assert result.success, result
            upload.assert_called_once_with(path, mimetype=mime, resumable=False)


asyncio.run(check_signal())
asyncio.run(check_google_chat())
