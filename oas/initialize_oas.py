from pathlib import Path
import shutil

root = Path(__file__).resolve().parent
config = root / 'config'
config.mkdir(exist_ok=True)
for source, destination in [('deploy.example.yaml', 'deploy.yaml'), ('template.json', 'oas1.json')]:
    target = config / destination
    if not target.exists():
        shutil.copy2(config / source, target)
print('OAS configuration ready. Existing configuration is preserved.')
