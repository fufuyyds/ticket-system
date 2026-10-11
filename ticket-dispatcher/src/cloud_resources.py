"""只读查询阿里云可选资源，并验证创建配置的地域、网络和镜像兼容性。"""
from __future__ import annotations

import json
from collections import Counter

from .cloud import AliyunEcsClient
from .cloud_images import latest_standard_ubuntu_image


class AliyunVpcClient(AliyunEcsClient):
    endpoint = 'https://vpc.aliyuncs.com/'
    version = '2016-04-28'


def _paged(client, action, params, container, item, *, size=100, token=False):
    result, next_token = [], ''
    for page in range(1, 51):
        paging = {'MaxResults': size, 'NextToken': next_token} if token else {'PageSize': size, 'PageNumber': page}
        data = client.request(action, {**params, **paging})
        rows = (data.get(container) or {}).get(item) or []
        result.extend(rows)
        if token:
            previous, next_token = next_token, str(data.get('NextToken') or '')
            if not next_token:
                return result
            if next_token == previous:
                raise ValueError('阿里云资源分页返回异常，请稍后重试')
        elif len(result) >= int(data.get('TotalCount', len(result))) or not rows:
            return result
    raise ValueError('资源列表过多，请缩小查询范围后重试')


def _inventory(client, config, resource):
    data = client.request('DescribeAvailableResource', {
        'RegionId': config.region_id, 'ZoneId': config.zone_id,
        'DestinationResource': resource, 'InstanceChargeType': 'PostPaid',
        'SpotStrategy': config.spot_strategy, 'IoOptimized': 'optimized',
        **({'InstanceType': config.instance_type} if resource == 'SystemDisk' else {}),
    })
    rows = []
    for zone in (data.get('AvailableZones') or {}).get('AvailableZone') or []:
        if config.zone_id and zone.get('ZoneId') != config.zone_id:
            continue
        for available in (zone.get('AvailableResources') or {}).get('AvailableResource') or []:
            if available.get('Type') != resource:
                continue
            rows.extend(row for row in (available.get('SupportedResources') or {}).get('SupportedResource') or []
                        if row.get('Status') == 'Available')
    return {str(row['Value']): row for row in rows if row.get('Value')}


def list_cloud_options(config, resource: str, *, vpc_id: str = '') -> list[dict]:
    client = AliyunEcsClient(config, timeout=15)
    region = {'RegionId': config.region_id}
    if resource == 'regions':
        data = client.request('DescribeRegions', {'AcceptLanguage': 'zh-CN', 'InstanceChargeType': 'PostPaid'})
        return [{'value': r['RegionId'], 'label': f"{r.get('LocalName') or r['RegionId']} · {r['RegionId']}"}
                for r in (data.get('Regions') or {}).get('Region') or []]
    if not config.region_id:
        raise ValueError('请先选择地域')
    if resource == 'zones':
        data = client.request('DescribeZones', {**region, 'InstanceChargeType': 'PostPaid', 'SpotStrategy': config.spot_strategy})
        return [{'value': r['ZoneId'], 'label': f"{r.get('LocalName') or r['ZoneId']} · {r['ZoneId']}"}
                for r in (data.get('Zones') or {}).get('Zone') or []]
    if resource == 'instance_types':
        if not config.zone_id:
            raise ValueError('请先选择可用区')
        inventory = _inventory(client, config, 'InstanceType')
        # 规格详情使用真实 CPU 架构，过滤无法执行现有 x86_64 Worker 的 ARM 规格。
        details = _paged(client, 'DescribeInstanceTypes', {'CpuArchitecture': 'X86'}, 'InstanceTypes', 'InstanceType', size=1600, token=True)
        return [{'value': r['InstanceTypeId'], 'label': f"{r['InstanceTypeId']} · {r.get('CpuCoreCount', '?')} 核 / {r.get('MemorySize', '?')} GiB"}
                for r in details if r.get('InstanceTypeId') in inventory
                and str(r.get('CpuArchitecture') or '').upper() in {'X86', 'X86_64'}]
    if resource == 'vswitches':
        if not config.zone_id:
            raise ValueError('请先选择可用区')
        rows = _paged(AliyunVpcClient(config, timeout=15), 'DescribeVSwitches',
                      {**region, 'ZoneId': config.zone_id}, 'VSwitches', 'VSwitch', size=50)
        return [{'value': r['VSwitchId'], 'label': f"{r.get('VSwitchName') or r['VSwitchId']} · {r['VSwitchId']}",
                 'vpc_id': r.get('VpcId', ''), 'zone_id': r.get('ZoneId', ''),
                 'available_ips': r.get('AvailableIpAddressCount', 0)} for r in rows
                if r.get('Status') == 'Available' and int(r.get('AvailableIpAddressCount') or 0) > 0]
    if resource == 'security_groups':
        if not vpc_id:
            raise ValueError('请先选择交换机')
        rows = _paged(client, 'DescribeSecurityGroups', {**region, 'VpcId': vpc_id},
                      'SecurityGroups', 'SecurityGroup', token=True)
        return [{'value': r['SecurityGroupId'], 'label': f"{r.get('SecurityGroupName') or r['SecurityGroupId']} · {r['SecurityGroupId']}",
                 'vpc_id': r.get('VpcId', '')} for r in rows if r.get('VpcId') == vpc_id]
    if resource == 'images':
        rows = _paged(client, 'DescribeImages', {**region, 'OSType': 'linux', 'Architecture': 'x86_64', 'Status': 'Available'},
                      'Images', 'Image')
        standard = latest_standard_ubuntu_image(rows)
        # 普通公共镜像只展示最新版本；自定义和共享的预装镜像继续保留。
        selected = ([standard] if standard else []) + [r for r in rows if r.get('ImageOwnerAlias') in {'self', 'others'}]
        names = Counter(r.get('ImageName') or r['ImageId'] for r in selected)
        options = []
        for image in selected:
            name = image.get('ImageName') or image['ImageId']
            label = 'Ubuntu 24.04 64位' if image is standard else name
            if image is not standard and names[name] > 1 and name != image['ImageId']:
                label = f"{name} · {image['ImageId']}"
            options.append({'value': image['ImageId'], 'label': label,
                            'owner': image.get('ImageOwnerAlias', ''), 'size': int(image.get('Size') or 20)})
        return options
    if resource == 'key_pairs':
        rows = _paged(client, 'DescribeKeyPairs', region, 'KeyPairs', 'KeyPair', size=50)
        return [{'value': r['KeyPairName'], 'label': r['KeyPairName']} for r in rows]
    if resource == 'disks':
        if not config.zone_id or not config.instance_type:
            raise ValueError('请先选择可用区和实例规格')
        labels = {'cloud_essd': 'ESSD 云盘', 'cloud_ssd': 'SSD 云盘', 'cloud_efficiency': '高效云盘',
                  'cloud_auto': 'ESSD AutoPL', 'cloud_essd_entry': 'ESSD Entry'}
        return [{'value': value, 'label': labels.get(value, value), 'min': row.get('Min', 20), 'max': row.get('Max', 2048)}
                for value, row in _inventory(client, config, 'SystemDisk').items()]
    raise ValueError('不支持的资源类型')


def validate_cloud_resources(config):
    client = AliyunEcsClient(config, timeout=15)
    switches = _paged(AliyunVpcClient(config, timeout=15), 'DescribeVSwitches',
                       {'RegionId': config.region_id, 'VSwitchId': config.v_switch_id},
                       'VSwitches', 'VSwitch', size=50)
    switch = next((r for r in switches if r.get('VSwitchId') == config.v_switch_id), None)
    if not switch or switch.get('ZoneId') != config.zone_id or switch.get('Status') != 'Available':
        raise ValueError('交换机与所选地域、可用区不匹配或不可用')
    if int(switch.get('AvailableIpAddressCount') or 0) < 1:
        raise ValueError('所选交换机没有可用 IP 地址')
    groups = client.request('DescribeSecurityGroups', {
        'RegionId': config.region_id, 'SecurityGroupIds': json.dumps([config.security_group_id]),
        'VpcId': switch['VpcId'], 'MaxResults': 100,
    })
    if not any(r.get('SecurityGroupId') == config.security_group_id and r.get('VpcId') == switch['VpcId']
               for r in (groups.get('SecurityGroups') or {}).get('SecurityGroup') or []):
        raise ValueError('安全组与所选交换机不属于同一 VPC')
    details = _paged(client, 'DescribeInstanceTypes', {'CpuArchitecture': 'X86'},
                     'InstanceTypes', 'InstanceType', size=1600, token=True)
    if not any(r.get('InstanceTypeId') == config.instance_type and str(r.get('CpuArchitecture') or '').upper() in {'X86', 'X86_64'} for r in details):
        raise ValueError('请选择可运行抢票 Worker 的 x86 实例规格')
    if config.instance_type not in _inventory(client, config, 'InstanceType'):
        raise ValueError('所选实例规格当前不可用，请刷新规格列表')
    disks = _inventory(client, config, 'SystemDisk')
    disk = disks.get(config.system_disk_category)
    if not disk or not int(disk.get('Min') or 20) <= config.system_disk_size <= int(disk.get('Max') or 2048):
        raise ValueError('系统盘类型或容量不受所选实例规格支持')
    for image_id in dict.fromkeys([config.image_id, config.biliticket_image_id, config.cppticket_image_id]):
        if not image_id:
            continue
        data = client.request('DescribeImages', {'RegionId': config.region_id, 'ImageId': image_id, 'PageSize': 100})
        image = next((r for r in (data.get('Images') or {}).get('Image') or [] if r.get('ImageId') == image_id), None)
        if not image or image.get('Status') != 'Available' or image.get('OSType') != 'linux' or image.get('Architecture') != 'x86_64':
            raise ValueError('所选镜像在当前账号、地域下不可用，或不是 x86_64 Linux 镜像')
        if int(image.get('Size') or 0) > config.system_disk_size:
            raise ValueError('系统盘容量小于所选镜像的最低要求')
    if config.key_pair_name:
        data = client.request('DescribeKeyPairs', {'RegionId': config.region_id, 'KeyPairName': config.key_pair_name, 'PageSize': 50})
        if not any(r.get('KeyPairName') == config.key_pair_name for r in (data.get('KeyPairs') or {}).get('KeyPair') or []):
            raise ValueError('所选密钥对在当前账号、地域下不存在')
