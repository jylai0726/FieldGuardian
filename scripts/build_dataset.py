"""python scripts/build_dataset.py --source datasets/original"""
import argparse
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from fieldguardian.app.dataset import build_manifest

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--source',type=Path,default=ROOT/'datasets'/'original')
    parser.add_argument('--output',type=Path,default=ROOT/'datasets'/'metadata')
    args=parser.parse_args()
    print(f'Indexed {build_manifest(args.source,args.output)} images; originals unchanged.')
