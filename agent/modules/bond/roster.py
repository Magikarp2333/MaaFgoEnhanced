"""Validate a six-slot roster and compute the per-member bond effects of equipped items."""
import math

from . import matcher

if __package__ and __package__.endswith(".modules.bond"):
    from ...core.inventory import positive_id as _id
    from ...core.storage import ProjectError as EditorError
    from ...battle.data.chaldea_roster import is_empty_member
else:
    from core.inventory import positive_id as _id
    from core.storage import ProjectError as EditorError
    from battle.data.chaldea_roster import is_empty_member


DEFAULT_OPTIONS = {'costLimit':117, 'bondBase':1200, 'preferredRarity':5,
                   'preferFullEquips':False, 'preferOwnerBond':False, 'allowedClassKeys':[],
                   'ownedServantsOnly':True, 'ownedEquipsOnly':True,
                   'modifyEquips':False, 'confirmedMlbOnly':False,
                   'excludeMaxBondServants':True,
                   'reservedSupportSlot':None, 'excludeServantIds':[], 'excludeBondSlots':[], 'currentCost':None}


def _integer(value, label, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise EditorError('bond_option_invalid', f'{label}必须是{minimum}～{maximum}的整数')
    return value


def _excluded_bond_slots(value, roster, supports):
    label = '“本次不计羁绊的号位”'
    if not isinstance(value, list) or any(type(slot) is not int or not 0 <= slot < len(roster) for slot in value):
        raise EditorError('bond_option_invalid', f'无法读取{label}，请重新打开“自动羁绊最大化”，从 1～6 号位中勾选已上阵的自有从者。')
    slots = set()
    for slot in value:
        if slot in slots:
            raise EditorError('bond_option_invalid', f'{label}中第{slot+1}号位重复。请重新打开“自动羁绊最大化”，每个号位只勾选一次。')
        if slot in supports:
            raise EditorError('bond_option_invalid', f'第{slot+1}号位是助战，本来就不计入自身羁绊。请在{label}中只勾选自有从者。')
        if not roster[slot]:
            raise EditorError('bond_option_invalid', f'第{slot+1}号位是空位，无法排除尚未上阵的从者。请在{label}中只勾选已上阵的自有从者。')
        slots.add(slot)
    return slots


def _read_roster(data):
    if not isinstance(data, dict) or not isinstance(data.get('team'), dict):
        raise EditorError('bond_team_invalid', '需要有效的当前编队')
    roster = []
    for key in ('onFieldSvts','backupSvts'):
        rows = data['team'].get(key)
        if rows is None: rows = []
        if not isinstance(rows, list) or len(rows) > 3 or any(x is not None and not isinstance(x, dict) for x in rows):
            raise EditorError('bond_team_invalid', '编队必须是六个有效槽位')
        rows = [None if is_empty_member(member) else member for member in rows]
        if any(m is not None and (
            (_id(m.get('svtId')) is None and not (
                m.get('supportType') == 'friend' and (m.get('svtId') is None
                or type(m.get('svtId')) is int and m['svtId'] == 0)))
            or m.get('supportType') not in (None,'none','friend','npc','fixed')) for m in rows):
            raise EditorError('bond_team_invalid', '已有成员的从者ID或类型无效，请先修正编队')
        roster.extend([*rows, *([None] * (3-len(rows)))])
    supports = [i for i,m in enumerate(roster) if m and m.get('supportType') in ('friend','npc','fixed')]
    if len(supports) > 1:
        raise EditorError('bond_team_invalid', '编队只能包含一个助战槽位')
    return roster, supports


def _first_equip(member, key):
    stored = member.get(key) or {}
    if not isinstance(stored, dict):
        raise EditorError('bond_team_invalid', '礼装字段必须是对象')
    # The top-level equipment is the primary choice. `candidates` contains alternates.
    legacy = member if key == 'equip1' else {}
    raw_id = stored.get('id')
    if raw_id is None:
        raw_id = legacy.get('ceId')
    limit_break = stored.get('limitBreak', legacy.get('ceLimitBreak')) is True
    return stored, _id(raw_id), limit_break


def _requires_mlb(equip):
    return any(isinstance(e, dict) and e.get('strength_status') == 99
               for e in (equip.get('bond') or {}).get('atlas_effects') or [])


_BOND_TARGET_LABELS = {
    'all':'全体', 'female':'女性', 'male':'男性',
    'saber_class':'剑阶', 'archer_class':'弓阶', 'lancer_class':'枪阶', 'rider_class':'骑阶',
    'caster_class':'术阶', 'assassin_class':'杀阶', 'berserker_class':'狂阶',
}


def _with_bond_source(equip, slot, key, limit_break):
    """Keep the wearer on this copy only. Owned and borrowed copies can share an ID."""
    bond = equip['bond']
    # The description may quote a different (e.g. owned, MLB) amount. Use only its target.
    target = str(bond.get('effect_desc') or '').partition('+')[0].strip()
    source = {
        'slot':slot, 'equipKey':key, 'equipId':int(equip['id']), 'name':equip.get('name'),
        'support':equip.get('_bond_support') is True,
        'limitBreak':limit_break if _requires_mlb(equip) else None,
        'targetLabel':_BOND_TARGET_LABELS.get(bond.get('target'), target or '符合条件的从者'),
    }
    return {**equip, '_bond_source':source}


def _bond_breakdown(servants, equips, bond_base, front_supports, *, front_bonus=True):
    """Explain only the two displayed teams, using the planner's adjusted effects and rounding."""
    effects = sorted(matcher.unique_family_equips(equips),
                     key=lambda e: (e['_bond_source']['slot'], e['_bond_source']['equipKey']))
    rows = []
    for servant in sorted(servants, key=lambda s: s['slot']):
        bonuses = []
        for equip in effects:
            percent = matcher.best_percent(equip, servant)
            flat = matcher.flat_bonus(equip)
            if not (percent or flat):
                continue
            conditional = bool(percent) and not matcher.target_matches(
                equip['bond'].get('target'), (servant.get('bond') or {}).get('tags') or [])
            bonuses.append({**equip['_bond_source'], 'percent':percent, 'flat':flat, 'conditional':conditional})
        base = matcher.base_points(bond_base, servant, front_supports) if front_bonus else bond_base
        percent = sum(b['percent'] for b in bonuses)
        flat = math.floor(sum(b['flat'] for b in bonuses))
        total = matcher.bond_points(base, percent, flat)
        rows.append({
            'slot':servant['slot'], 'servantId':int(servant['id']),
            'frontPercent':matcher.front_bond_percent(servant) if front_bonus else 0, 'basePoints':base,
            'percent':percent, 'percentPoints':total - base - flat, 'flatPoints':flat,
            'total':total, 'bonuses':bonuses,
        })
    return rows
