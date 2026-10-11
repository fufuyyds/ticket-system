"""服务器配置和自动创建共用的普通 Ubuntu 镜像筛选。"""
from __future__ import annotations

import re


def latest_standard_ubuntu_image(images: list[dict]) -> dict | None:
    candidates = []
    for image in images:
        text = ' '.join(str(image.get(key) or '') for key in
                        ('ImageId', 'ImageName', 'OSName', 'OSNameEn')).lower()
        if ('ubuntu' not in text or not re.search(r'(?<!\d)24[._ -]04(?!\d)', text)
                or any(marker in text for marker in ('gpu', 'cuda', 'nvidia'))
                or image.get('ImageOwnerAlias', 'system') != 'system'
                or image.get('OSType', 'linux') != 'linux'
                or image.get('Architecture', 'x86_64') != 'x86_64'
                or image.get('Status', 'Available') != 'Available'):
            continue
        candidates.append(image)
    return max(candidates, key=lambda image: (str(image.get('CreationTime') or ''),
                                            str(image.get('ImageId') or '')), default=None)
