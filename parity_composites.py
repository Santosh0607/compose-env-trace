"""Compare generated, synthetic embedded references with Docker Compose config (POSIX)."""
import argparse
import itertools
import json
from pathlib import Path
import shutil
import tempfile

import compose_env_trace as trace
import parity


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--standalone')
    args = parser.parse_args()
    exe = shutil.which(args.standalone or 'docker')
    if not exe:
        print('UNEXECUTED: Compose renderer unavailable')
        return 77
    command = [str(Path(exe).resolve())] + ([] if args.standalone else ['compose'])
    forms = [('PREVIEW_LEFT', ''), ('', 'PREVIEW_RIGHT'), ('postgresql://app:', '@db/app'), (' ', ' ')]
    states = (None, '', 'SYNTHETIC_VALUE')
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        env = parity.isolated_env(folder)
        lines = ['services:', '  web:', '    image: busybox', '    environment:']
        layers = [[], [], []]
        checks = []
        for no, ((left, right), first, second, shell) in enumerate(itertools.product(forms, states, states, states)):
            name, key = 'OUT' + str(no), 'IN' + str(no)
            lines.append(f'      {name}: "{left}${{{key}}}{right}"')
            origins = []
            for layer, (role, val) in enumerate(zip(('input[1]', 'input[2]', 'shell-snapshot'), (first, second, shell))):
                if val is not None:
                    value = val + str(layer) if val else ''
                    layers[layer].append(f'{key}={value}')
                    origins.append((role, len(layers[layer]), value))
                    if layer == 2:
                        env[key] = value
            checks.append((name, origins, left + (origins[-1][2] if origins else '') + right))
        yaml = '\n'.join(lines) + '\n'
        data = ['\n'.join(part) + '\n' for part in layers]
        (folder/'compose.yaml').write_text(yaml, encoding='utf-8')
        for pos, name in enumerate(('one.env', 'two.env')):
            (folder/name).write_text(data[pos], encoding='utf-8')
        try:
            raw = parity.run(command + ['-p', 'demo', '-f', 'compose.yaml', '--env-file', 'one.env',
                                  '--env-file', 'two.env', 'config', '--format', 'json'], folder, env)
            rendered = json.loads(raw)['services']['web']['environment']
            def loc(entry):
                role, line, value = entry
                return dict(source=role, line=line, state='nonempty' if value else 'empty')
            for name, origins, whole in checks:
                result = trace.trace('web', name, yaml, [], data[:2], data[2])
                detail = result['interpolation']
                if (rendered.get(name) != whole or result['result'] != 'nonempty'
                    or result['winner']['kind'] != 'composite' or not detail.get('literal_text_present')
                    or detail['status'] != ('resolved' if origins else 'missing-input')
                    or detail['from'] != (loc(origins[-1]) if origins else None)
                    or detail['shadowed'] != [loc(row) for row in reversed(origins[:-1])]):
                    print('FAIL composite fixture', name)
                    return 1
        except (parity.Failure, json.JSONDecodeError, KeyError, ValueError, trace.Declined):
            print('FAIL composite matrix; raw renderer output omitted')
            return 1
        print(f'{len(checks)} synthetic composite expressions matched; renderer output not logged.')
        return 0


if __name__ == '__main__':
    raise SystemExit(main())
