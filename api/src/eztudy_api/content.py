"""Authorized publication and canonical selection. No agent execution."""
import hashlib
import io
import zipfile
from datetime import datetime, timezone
from typing import Annotated, Literal

from bson import BSON
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from pymongo.errors import DuplicateKeyError
from starlette.concurrency import run_in_threadpool

from .auth import authenticated_user
from .database import account_for, accounts, database
from .reader_epub import fetch_reader_html, private_reader_epub, item_epub, text_epub
from eztudy_publishing.schema import validate, revision

router = APIRouter(prefix='/api/content')
programs = database.programs
item_progress = database.item_progress
item_holds = database.item_holds
credentials = database.publication_credentials
epub_assets = database.epub_assets
MAX_EPUB_BYTES = 10 * 1024 * 1024
MAX_PUBLICATION_BODY_BYTES = 2_000_000
MAX_SELECTION_BODY_BYTES = 4_096


class Publication(BaseModel):
    model_config = ConfigDict(extra='forbid')
    program: dict
    expected_revision: str | None = None


class Selection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    program_id: str = Field(min_length=1, max_length=200)


class Completion(BaseModel):
    model_config = ConfigDict(extra='forbid')
    completed: bool


class Hold(BaseModel):
    model_config = ConfigDict(extra='forbid')
    held: bool


def publisher(authorization: str = Header(default='')):
    if not authorization.startswith('Bearer '):
        raise HTTPException(401, 'A publishing credential is required.')
    digest = hashlib.sha256(authorization[7:].encode()).hexdigest()
    grant = credentials.find_one({'_id': digest, 'revoked': False})
    if not grant or not accounts.find_one({'id': grant['account_id'], 'tenant_id': grant['tenant_id']}):
        raise HTTPException(401, 'Invalid publishing credential.')
    return grant


def authorized_program(grant, program_id):
    if 'content:publish' not in grant.get('scopes', []) or program_id not in grant.get('program_ids', []):
        raise HTTPException(403, 'This credential cannot access that Program.')


@router.get('/published')
def published(grant=Depends(publisher)):
    """The agent sees only Programs allowed by its installed credential."""
    if 'content:publish' not in grant.get('scopes', []):
        raise HTTPException(403, 'This credential cannot read Programs.')
    allowed = grant.get('program_ids', [])
    records = programs.find({'tenant_id': grant['tenant_id'], 'program_id': {'$in': allowed}},
                            {'_id': 0, 'program': 1, 'receipt': 1}).sort('program_id', 1)
    return {'programs': [{'id': record['program']['id'], 'title': record['program']['title'],
                          'receipt': record['receipt']} for record in records]}


@router.get('/published/{program_id}')
def published_program(program_id: str, grant=Depends(publisher)):
    authorized_program(grant, program_id)
    record = programs.find_one({'tenant_id': grant['tenant_id'], 'program_id': program_id},
                               {'_id': 0, 'program': 1, 'receipt': 1})
    if not record:
        raise HTTPException(404, 'Program is not published.')
    return record



def stored_epub(tenant_id, program_id, asset_id, metadata_only=False):
    projection = {'data': 0} if metadata_only else None
    record = epub_assets.find_one({'_id': ':'.join((tenant_id, program_id, asset_id))}, projection)
    if not record:
        raise HTTPException(404, 'EPUB attachment not found in this Program.')
    return record


def save_epub(program_id, data, grant):
    authorized_program(grant, program_id)
    if not data or len(data) > MAX_EPUB_BYTES:
        raise HTTPException(413, 'EPUB must be at most 10 MiB.')
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as book:
            entries = book.infolist()
            names = [entry.filename for entry in entries]
            if (len(entries) > 5000 or len(names) != len(set(names))
                    or sum(entry.file_size for entry in entries) > 100 * 1024 * 1024
                    or any(entry.flag_bits & 1 for entry in entries)
                    or any(name.startswith('/') or '..' in name.split('/') for name in names)
                    or 'META-INF/container.xml' not in names
                    or book.getinfo('mimetype').file_size != 20
                    or book.read('mimetype') != b'application/epub+zip'
                    or not any(name.endswith('.opf') for name in names)):
                raise ValueError('Invalid EPUB archive')
    except (zipfile.BadZipFile, KeyError, ValueError, RuntimeError) as error:
        raise HTTPException(422, 'Provide a valid, unencrypted EPUB archive (max 100 MiB expanded).') from error
    digest = hashlib.sha256(data).hexdigest()
    key = ':'.join((grant['tenant_id'], program_id, digest))
    record = {'_id': key, 'tenant_id': grant['tenant_id'], 'program_id': program_id,
              'sha256': digest, 'size_bytes': len(data), 'data': data,
              'uploaded_at': datetime.now(timezone.utc).isoformat()}
    try:
        epub_assets.update_one({'_id': key}, {'$setOnInsert': record}, upsert=True)
    except DuplicateKeyError:
        # Another identical upload won the insert; content-addressed bytes match.
        stored_epub(grant['tenant_id'], program_id, digest, metadata_only=True)
    return {'epub_asset_id': digest, 'size_bytes': len(data), 'program_id': program_id}


@router.post('/published/{program_id}/epub-assets')
async def upload_epub(program_id: str, request: Request, grant=Depends(publisher)):
    authorized_program(grant, program_id)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_EPUB_BYTES:
            raise HTTPException(413, 'EPUB must be at most 10 MiB.')
        data.extend(chunk)
    return await run_in_threadpool(save_epub, program_id, bytes(data), grant)


@router.get('/published/{program_id}/epub-assets/{asset_id}')
def inspect_epub(program_id: str, asset_id: str, grant=Depends(publisher)):
    authorized_program(grant, program_id)
    record = stored_epub(grant['tenant_id'], program_id, asset_id)
    return epub_response(bytes(record['data']), 'reading')


def checked(payload, grant):
    try:
        program = validate(payload.program)
    except (ValueError, TypeError) as error:
        raise HTTPException(422, str(error)) from error
    authorized_program(grant, program['id'])
    for item in program['items']:
        if item.get('epub_asset_id'):
            stored_epub(grant['tenant_id'], program['id'], item['epub_asset_id'], metadata_only=True)
    return program


def check(payload: Publication, grant=Depends(publisher)):
    program = checked(payload, grant)
    return {'valid': True, 'program_id': program['id'], 'revision': revision(program), 'items': len(program['items'])}


def publish(payload: Publication, grant=Depends(publisher)):
    program = checked(payload, grant)
    digest = revision(program)
    key = grant['tenant_id'] + ':' + program['id']
    existing = programs.find_one({'_id': key})
    if existing and existing['revision'] == digest:
        return existing['receipt'] | {'unchanged': True}
    if (existing['revision'] if existing else None) != payload.expected_revision:
        raise HTTPException(409, 'Published revision changed. Inspect the current source/receipt before publishing.')
    receipt = {'id': hashlib.sha256((key + ':' + digest).encode()).hexdigest(),
               'program_id': program['id'], 'revision': digest,
               'published_at': datetime.now(timezone.utc).isoformat()}
    version = {'program': program, 'receipt': receipt}
    record = {'_id': key, 'tenant_id': grant['tenant_id'], 'account_id': grant['account_id'],
              'generation': (existing.get('generation', 0) if existing else 0) + 1,
              'program_id': program['id'], 'revision': digest, 'program': program, 'receipt': receipt,
              'versions': (existing['versions'] if existing else []) + [version]}
    if len(BSON.encode(record)) > 12_000_000:
        raise HTTPException(422, 'Publication history capacity reached; no content was changed.')
    try:
        if existing:
            result = programs.replace_one({'_id': key, 'revision': payload.expected_revision, 'generation': existing.get('generation')}, record)
            if result.modified_count != 1:
                current = programs.find_one({'_id': key})
                if current and current['revision'] == digest:
                    return current['receipt'] | {'unchanged': True}
                raise HTTPException(409, 'Concurrent publication; no content was changed.')
        else:
            programs.insert_one(record)
    except DuplicateKeyError:
        current = programs.find_one({'_id': key})
        if current and current['revision'] == digest:
            return current['receipt'] | {'unchanged': True}
        raise HTTPException(409, 'Concurrent publication; no content was changed.')
    # Only a first publication selects automatically. Existing selection is preserved.
    accounts.update_one({
        'id': grant['account_id'],
        '$or': [{'selected_program_id': None}, {'selected_program_id': {'$exists': False}}],
    }, {'$set': {'selected_program_id': program['id']}})
    return receipt | {'unchanged': False}


async def publication_from(request: Request) -> Publication:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_PUBLICATION_BODY_BYTES:
            raise HTTPException(413, 'Publication request is too large.')
        body.extend(chunk)
    try:
        return Publication.model_validate_json(bytes(body))
    except ValidationError as error:
        raise HTTPException(422, 'Invalid publication request.') from error


async def selection_from(request: Request) -> Selection:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_SELECTION_BODY_BYTES:
            raise HTTPException(413, 'Program selection request is too large.')
        body.extend(chunk)
    try:
        return Selection.model_validate_json(bytes(body))
    except ValidationError as error:
        raise HTTPException(422, 'Invalid Program selection request.') from error


@router.post('/check')
async def check_route(request: Request, grant=Depends(publisher)):
    payload = await publication_from(request)
    return await run_in_threadpool(check, payload, grant)


@router.post('/publish')
async def publish_route(request: Request, grant=Depends(publisher)):
    payload = await publication_from(request)
    return await run_in_threadpool(publish, payload, grant)


def view(account):
    records = list(programs.find({'tenant_id': account['tenant_id']}, {'program': 1, 'receipt': 1}).sort('program_id', 1))
    selected = account.get('selected_program_id')
    scope = {'tenant_id': account['tenant_id'], 'account_id': account['id'], 'program_id': selected}
    flagged = lambda store: [record['item_id'] for record in store.find(scope, {'_id': 0, 'item_id': 1})] if selected else []
    return {'programs': [record['program'] for record in records],
            'selected_program_id': account.get('selected_program_id'),
            'completed_item_ids': flagged(item_progress),
            'held_item_ids': flagged(item_holds),
            'receipts': [record['receipt'] for record in records]}


@router.get('')
def read(response: Response, subject: str = Depends(authenticated_user)):
    response.headers['Cache-Control'] = 'no-store'
    return view(account_for(subject))


def select(selection: Selection, subject: str):
    account = account_for(subject)
    if not programs.find_one({'_id': account['tenant_id'] + ':' + selection.program_id}):
        raise HTTPException(404, 'Program not found.')
    accounts.update_one({'id': account['id']}, {'$set': {'selected_program_id': selection.program_id}})
    return view(account_for(subject))


@router.post('/selection')
async def select_route(request: Request, subject: str = Depends(authenticated_user)):
    selection = await selection_from(request)
    return await run_in_threadpool(select, selection, subject)


def set_item_flag(store, program_id: str, item_id: str, on: bool, subject: str):
    """One learner's per-Item mark (completed, on hold) in the selected Program; presence means set."""
    account = account_for(subject)
    if account.get('selected_program_id') != program_id:
        raise HTTPException(409, 'Select this Program before changing this Item.')
    record = programs.find_one({'_id': account['tenant_id'] + ':' + program_id})
    if not record or not any(item['id'] == item_id for item in record['program']['items']):
        raise HTTPException(404, 'Item not found in the selected Program.')
    key = ':'.join((account['tenant_id'], account['id'], program_id, item_id))
    if on:
        store.update_one({'_id': key}, {'$set': {'tenant_id': account['tenant_id'],
            'account_id': account['id'], 'program_id': program_id, 'item_id': item_id}}, upsert=True)
    else:
        store.delete_one({'_id': key})


@router.post('/programs/{program_id}/items/{item_id}/completion')
def set_completion(program_id: str, item_id: str, completion: Completion, response: Response,
                   subject: str = Depends(authenticated_user)):
    response.headers['Cache-Control'] = 'no-store'
    set_item_flag(item_progress, program_id, item_id, completion.completed, subject)
    return {'item_id': item_id, 'completed': completion.completed}


@router.post('/programs/{program_id}/items/{item_id}/hold')
def set_hold(program_id: str, item_id: str, hold: Hold, response: Response,
             subject: str = Depends(authenticated_user)):
    """Mark an Item the learner is waiting on (a library hold, a pending order) or clear it."""
    response.headers['Cache-Control'] = 'no-store'
    set_item_flag(item_holds, program_id, item_id, hold.held, subject)
    return {'item_id': item_id, 'held': hold.held}


@router.delete('/programs/{program_id}/items/{item_id}')
def delete_item(program_id: str, item_id: str, response: Response, subject: str = Depends(authenticated_user)):
    """Remove one Item from the learner's published Program as a new published revision."""
    response.headers['Cache-Control'] = 'no-store'
    account = account_for(subject)
    key = account['tenant_id'] + ':' + program_id
    existing = programs.find_one({'_id': key})
    if not existing or not any(item['id'] == item_id for item in existing['program']['items']):
        raise HTTPException(404, 'Item not found.')
    program = {**existing['program'], 'items': [item for item in existing['program']['items'] if item['id'] != item_id]}
    digest = revision(program)
    receipt = {'id': hashlib.sha256((key + ':' + digest).encode()).hexdigest(), 'program_id': program_id,
               'revision': digest, 'published_at': datetime.now(timezone.utc).isoformat()}
    result = programs.update_one(
        {'_id': key, 'revision': existing['revision'], 'generation': existing.get('generation')},
        {'$set': {'program': program, 'revision': digest, 'receipt': receipt},
         '$inc': {'generation': 1}, '$push': {'versions': {'program': program, 'receipt': receipt}}})
    if result.modified_count != 1:
        raise HTTPException(409, 'Program changed concurrently; nothing was deleted.')
    for store in (item_progress, item_holds):
        store.delete_many({'tenant_id': account['tenant_id'], 'program_id': program_id, 'item_id': item_id})
    return view(account_for(subject))


@router.get('/programs/{program_id}/items/{item_id}/private-epub')
def reader_epub(program_id: str, item_id: str, subject: str = Depends(authenticated_user), notes: bool = False):
    """Export the tenant's canonical Item, or its declared reader source."""
    account = account_for(subject)
    record = programs.find_one({'_id': account['tenant_id'] + ':' + program_id})
    item = next((item for item in (record or {}).get('program', {}).get('items', [])
                 if item['id'] == item_id), None)
    if not item:
        raise HTTPException(404, 'Item not found.')
    try:
        if item.get('epub_asset_id') and not notes:
            record = stored_epub(account['tenant_id'], program_id, item['epub_asset_id'])
            epub = bytes(record['data'])
        elif item.get('reader_url') and not notes:
            source_html, url = fetch_reader_html(item['reader_url'])
            epub = private_reader_epub(source_html=source_html, source_url=url, title=item['title'])
        else:
            epub = item_epub(item)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return epub_response(epub, item_id)


def epub_response(epub: bytes, filename: str = 'reading'):
    return Response(content=epub, media_type='application/epub+zip', headers={
        'Content-Disposition': f'attachment; filename="{filename}.epub"', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})


class TextExport(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    kind: Literal['text']
    title: str = Field(min_length=1, max_length=200)
    markdown: str = Field(min_length=1, max_length=100000)


class ArticleExport(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    kind: Literal['article']
    url: str = Field(min_length=1, max_length=2000)
    title: str = Field(default='', max_length=200)


export_input = TypeAdapter(Annotated[TextExport | ArticleExport, Field(discriminator='kind')])


def create_epub(payload: TextExport | ArticleExport):
    try:
        if isinstance(payload, TextExport):
            return epub_response(text_epub(title=payload.title, markdown=payload.markdown))
        source_html, url = fetch_reader_html(payload.url)
        return epub_response(private_reader_epub(source_html=source_html, source_url=url, title=payload.title))
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.post('/private-epub')
async def create_epub_route(request: Request, subject: str = Depends(authenticated_user)):
    # Standalone exports require an admitted account; content is never persisted.
    await run_in_threadpool(account_for, subject)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 650000:
            raise HTTPException(413, 'The export is too large. Use at most 100,000 characters.')
        body.extend(chunk)
    try:
        payload = export_input.validate_json(bytes(body))
    except ValidationError as error:
        raise HTTPException(422, 'Provide an article URL or a title and text (up to 100,000 characters).') from error
    return await run_in_threadpool(create_epub, payload)
