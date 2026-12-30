"""Project architecture appearance. The Putian library remains the source of native effects."""

WHITE = 'white'
LEGACY = 'legacy'
MODES = (WHITE, LEGACY)


def architecture_palette(mode, items, inputs):
    if mode not in MODES:
        raise ValueError('未知建筑外观 '+str(mode))
    if mode == WHITE:
        return '#FFFFFF', {'outline': ('#303030', 235), 'floor': ('#5C6468', 204)}
    outline_opacity = round(inputs.get('outline', {}).get('opacity', 100)*2.55+1e-6)
    return items[168]['rgb'], {'outline': ('#9B9B9B', outline_opacity), 'floor': ('#AFAFAF', 255)}


def has_white_alternate(meta):
    return meta['kind'] == 'project' and any(row['role'] == 'white' for row in meta['layers'])
