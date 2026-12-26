"""通用设置持久化服务：设置表 + 提供方加密密钥 + 快捷键表。"""

import uuid

from sqlmodel import Session, select

from ..db.models import ApiProvider, Setting, Shortcut
from ..schemas.settings import (
    GeneralSettingsRead,
    ModelSettingsRead,
    ProviderCreate,
    ProviderRead,
    ProviderWrite,
    SettingsRead,
    SettingsWrite,
    ShortcutBindingRead,
    ShortcutAction,
    Theme,
)
from .crypto import decrypt_secret, encrypt_secret, mask_secret

DEFAULT_PROVIDER = ProviderRead(
    id="local-default",
    type="local",
    name="",
    baseUrl="",
    model="",
)

DEFAULT_MODEL = ModelSettingsRead(
    model="",
    reasoningLevel="",
    configs=[
        {
            "id": "model-default",
            "model": "",
            "reasoningLevel": "",
            "contextSize": 300 * 1024,
            "contextMax": 300 * 1024,
        }
    ],
)

DEFAULT_SHORTCUTS = [
    ShortcutBindingRead(action=ShortcutAction.capture_ocr, binding="Alt+Shift+S"),
    ShortcutBindingRead(action=ShortcutAction.capture_translate, binding="Alt+Shift+T"),
    ShortcutBindingRead(action=ShortcutAction.capture_prompt, binding="Alt+Shift+G"),
    ShortcutBindingRead(action=ShortcutAction.image_enhance, binding="Alt+Shift+H"),
    ShortcutBindingRead(action=ShortcutAction.translate_page, binding="Alt+Shift+P"),
    ShortcutBindingRead(action=ShortcutAction.control_browser, binding="Alt+Shift+B"),
]
_SHORTCUT_ORDER = {item.action.value: index for index, item in enumerate(DEFAULT_SHORTCUTS)}


def _get_setting(session: Session, key: str) -> str | None:
    row = session.get(Setting, key)
    return row.value if row else None


def _set_setting(session: Session, key: str, value: str) -> None:
    row = session.get(Setting, key)
    if row:
        row.value = value
    else:
        session.add(Setting(key=key, value=value))


def _plain_existing(encrypted: str | None, passphrase: str) -> str:
    """解密已保存密钥，供本地授权扩展回显到输入框。"""
    if not encrypted:
        return ""
    try:
        return decrypt_secret(encrypted, passphrase)
    except ValueError:
        return ""


def _mask_existing(encrypted: str | None, passphrase: str) -> str:
    if not encrypted:
        return ""
    try:
        return mask_secret(decrypt_secret(encrypted, passphrase))
    except ValueError:
        return "****"


def load_settings(session: Session, passphrase: str) -> SettingsRead:
    rows = session.exec(select(ApiProvider)).all()
    providers = [
        ProviderRead(
            id=row.id,
            type=row.type,  # type: ignore[arg-type]
            name=row.name,
            baseUrl=row.base_url,
            model=row.model,
            apiKey=_plain_existing(row.api_key_enc, passphrase),
            apiKeyMasked=_mask_existing(row.api_key_enc, passphrase),
        )
        for row in rows
    ]
    if not providers:
        providers = [DEFAULT_PROVIDER.model_copy()]

    word_assistant = (_get_setting(session, "word_selection_assistant") or "true").lower() == "true"
    selection_translate = (_get_setting(session, "selection_translate") or "true").lower() == "true"
    document_parsing_mode = _get_setting(session, "document_parsing_mode") or "auto"
    if document_parsing_mode not in ("local", "auto", "api"):
        document_parsing_mode = "auto"
    document_rich_layout = (
        _get_setting(session, "document_rich_layout") or "true"
    ).lower() == "true"
    image_model = _get_setting(session, "image_model") or ""
    image_provider_id = _get_setting(session, "image_provider_id") or ""
    theme_value = _get_setting(session, "theme") or Theme.light.value
    model_json = _get_setting(session, "model")
    model = (
        ModelSettingsRead.model_validate_json(model_json) if model_json else DEFAULT_MODEL.model_copy()
    )

    shortcut_rows = session.exec(select(Shortcut)).all()
    shortcuts = (
        [
            ShortcutBindingRead(action=row.action, binding=row.binding)  # type: ignore[arg-type]
            for row in shortcut_rows
        ]
        if shortcut_rows
        else [item.model_copy() for item in DEFAULT_SHORTCUTS]
    )
    # 兼容旧数据：后端新增的动作若不在已保存列表里则补上默认快捷键
    present_shortcuts = {item.action for item in shortcuts}
    for default_item in DEFAULT_SHORTCUTS:
        if default_item.action not in present_shortcuts:
            shortcuts.append(default_item.model_copy())
    shortcuts.sort(
        key=lambda item: _SHORTCUT_ORDER.get(item.action.value, len(_SHORTCUT_ORDER))
    )

    return SettingsRead(
        general=GeneralSettingsRead(
            providers=providers,
            wordSelectionAssistant=word_assistant,
            selectionTranslate=selection_translate,
            documentParsingMode=document_parsing_mode,
            documentRichLayout=document_rich_layout,
            imageModel=image_model,
            imageProviderId=image_provider_id,
        ),
        model=model,
        shortcuts=shortcuts,
        theme=Theme(theme_value),
    )


def save_settings(session: Session, payload: SettingsWrite, passphrase: str) -> SettingsRead:
    rows = session.exec(select(ApiProvider)).all()
    existing = {
        row.id: (row.name, row.type, row.base_url, row.api_key_enc)
        for row in rows
    }
    for row in rows:
        session.delete(row)
    session.flush()

    for provider in payload.general.providers:
        previous = existing.get(provider.id)
        encrypted = previous[3] if previous else None
        provider_changed = previous is not None and (
            previous[0] != provider.name or previous[1] != provider.type.value
        )
        if provider.apiKey == "":
            encrypted = None
        elif provider.apiKey:
            if provider.apiKey != _plain_existing(encrypted, passphrase):
                encrypted = encrypt_secret(provider.apiKey, passphrase)
        elif provider_changed:
            # 切换提供方后绝不复用旧服务的密钥
            encrypted = None
        session.add(
            ApiProvider(
                id=provider.id,
                type=provider.type.value,
                name=provider.name,
                base_url=provider.baseUrl,
                model=provider.model,
                api_key_enc=encrypted,
            )
        )

    for row in session.exec(select(Shortcut)).all():
        session.delete(row)
    session.flush()
    for shortcut in payload.shortcuts:
        session.add(Shortcut(action=shortcut.action.value, binding=shortcut.binding))

    _set_setting(session, "word_selection_assistant", str(payload.general.wordSelectionAssistant).lower())
    _set_setting(session, "selection_translate", str(payload.general.selectionTranslate).lower())
    _set_setting(session, "document_parsing_mode", payload.general.documentParsingMode)
    _set_setting(session, "document_rich_layout", str(payload.general.documentRichLayout).lower())
    _set_setting(session, "image_model", payload.general.imageModel.strip())
    _set_setting(session, "image_provider_id", payload.general.imageProviderId.strip())
    _set_setting(session, "theme", payload.theme.value)
    _set_setting(session, "model", payload.model.model_dump_json())
    session.commit()
    return load_settings(session, passphrase)


def reset_settings(
    session: Session,
    passphrase: str,
    scope: str | None = None,
) -> SettingsRead:
    if scope in (None, "general"):
        for row in session.exec(select(ApiProvider)).all():
            session.delete(row)
        session.add(
            ApiProvider(
                id=DEFAULT_PROVIDER.id,
                type=DEFAULT_PROVIDER.type.value,
                name=DEFAULT_PROVIDER.name,
                base_url=DEFAULT_PROVIDER.baseUrl,
                model=DEFAULT_PROVIDER.model,
            )
        )
        _set_setting(session, "word_selection_assistant", "true")
        _set_setting(session, "selection_translate", "true")
        _set_setting(session, "document_parsing_mode", "auto")
        _set_setting(session, "document_rich_layout", "true")
        _set_setting(session, "image_model", "")
        _set_setting(session, "image_provider_id", "")
    if scope in (None, "model"):
        _set_setting(session, "model", DEFAULT_MODEL.model_dump_json())
    if scope in (None, "shortcuts"):
        for row in session.exec(select(Shortcut)).all():
            session.delete(row)
        for shortcut in DEFAULT_SHORTCUTS:
            session.add(Shortcut(action=shortcut.action.value, binding=shortcut.binding))
    if scope in (None, "theme"):
        _set_setting(session, "theme", Theme.light.value)
    session.commit()
    return load_settings(session, passphrase)


def add_provider(
    session: Session,
    payload: ProviderCreate,
    passphrase: str,
) -> list[ProviderRead]:
    current = load_settings(session, passphrase)
    providers = [
        ProviderWrite(
            id=item.id,
            type=item.type,
            name=item.name,
            baseUrl=item.baseUrl,
            model=item.model,
            apiKey=item.apiKey,
        )
        for item in current.general.providers
    ]
    providers.append(
        ProviderWrite(
            id=payload.id or uuid.uuid4().hex,
            type=payload.type,
            name=payload.name,
            baseUrl=payload.baseUrl,
            model=payload.model,
            apiKey=payload.apiKey,
        )
    )
    updated = save_settings(
        session,
        SettingsWrite(
            general={
                "providers": providers,
                "wordSelectionAssistant": current.general.wordSelectionAssistant,
                "selectionTranslate": current.general.selectionTranslate,
                "documentParsingMode": current.general.documentParsingMode,
                "documentRichLayout": current.general.documentRichLayout,
                "imageModel": current.general.imageModel,
                "imageProviderId": current.general.imageProviderId,
            },
            model=current.model.model_dump(),
            shortcuts=current.shortcuts,
            theme=current.theme,
        ),
        passphrase,
    )
    return updated.general.providers


def rotate_secret_passphrase(session: Session, old_passphrase: str, new_passphrase: str) -> None:
    """更换接入令牌时，用旧口令解密并用新口令重加密已保存的提供商密钥。"""
    changed = False
    for row in session.exec(select(ApiProvider)).all():
        if not row.api_key_enc:
            continue
        try:
            plain = decrypt_secret(row.api_key_enc, old_passphrase)
        except ValueError:
            # 旧密钥已无法解密时保持原样，避免破坏已有数据
            continue
        row.api_key_enc = encrypt_secret(plain, new_passphrase)
        changed = True
    if changed:
        session.commit()
