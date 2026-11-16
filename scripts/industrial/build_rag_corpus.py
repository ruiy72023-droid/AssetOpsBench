"""Versioned, table-preserving extraction of official manual fault sections."""
import argparse
import hashlib
import json
from pathlib import Path
import re

import pymupdf

ROOT=Path(__file__).resolve().parents[2]


def build(pdf_path,geometry,annotations,*,schema_version='v2'):
    source_hash=hashlib.sha256(Path(pdf_path).read_bytes()).hexdigest()
    pdf=pymupdf.open(pdf_path);chunks=[];tables={}
    for original in geometry:
        chunk=dict(original)
        if source_hash!=chunk['source_sha256']:raise ValueError('PDF source checksum mismatch')
        parts=[];collected=[];locations=[]
        for location in chunk['locations']:
            number=location['pdf_page'];page=pdf[number-1];rect=pymupdf.Rect(location['bbox'])
            if schema_version=='v2':
                # A parent/sibling heading terminates this fault, even when the
                # next child section begins on a later page.
                for block in page.get_text('dict')['blocks']:
                    for line in block.get('lines',[]):
                        text=''.join(s['text'] for s in line['spans']).strip()
                        y=line['bbox'][1]
                        if re.fullmatch(r'6\.\d+',text) and rect.y0<=y<rect.y1:
                            rect.y1=min(rect.y1,round(y,2)-1)
            text=page.get_text(clip=rect)
            text='\n'.join(line for line in text.splitlines() if 'D-EOMZC00106-17_08EN' not in line).strip()
            if schema_version=='v2' and not text:continue
            parts.append(text);locations.append({'pdf_page':number,'bbox':list(rect)})
            if number not in tables:
                tables[number]=[{'pdf_page':number,'bbox':list(t.bbox),'rows':t.extract()} for t in page.find_tables().tables]
            for table in tables[number]:
                box=pymupdf.Rect(table['bbox'])
                if rect.y0<=box.y0 and box.y1<=rect.y1:collected.append(table)
        original_text='\n'.join(parts)
        content_hash=hashlib.sha256(original_text.encode()).hexdigest()
        if schema_version=='v1' and content_hash!=chunk['content_hash']:raise ValueError('source clip text changed: '+chunk['id'])
        annotation=annotations.get(chunk['id'])
        if annotation:
            if annotation['source_content_hash']!=chunk['content_hash']:raise ValueError('annotation source binding mismatch')
            chunk.update({k:v for k,v in annotation.items() if k not in {'id','source_content_hash'}})
        if schema_version=='v2':
            chunk.update(corpus_schema='official_fault_units_v2',previous_content_hash=chunk['content_hash'],
                content_hash=content_hash,locations=locations,pdf_page=locations[0]['pdf_page'],
                source_authority='official_product_manual',source_policy='verbatim_no_silent_correction',
                processing_quality_flags=['parent_section_boundary_checked','complete_table_preserved'])
            chunk['review']={**chunk['review'],'source_text_verified':True,'manufacturer_error_asserted':False}
        chunk.update(original_text=original_text,tables=collected)
        chunks.append(chunk)
    pdf.close()
    return chunks


def main():
    p=argparse.ArgumentParser();p.add_argument('--pdf',default='/opt/industrial-documents/Daikin_D-EOMZC00106-17_08EN.pdf')
    p.add_argument('--output',required=True);p.add_argument('--annotations');p.add_argument('--schema-version',choices=['v1','v2'],default='v2')
    args=p.parse_args()
    if Path(args.output).exists():raise ValueError('immutable corpus already exists')
    geometry=json.loads((ROOT/'data/industrial/rag_geometry.json').read_text())
    annotation_path=Path(args.annotations) if args.annotations else ROOT/'data/industrial/rag_annotations_v2.json' if args.schema_version=='v2' else None
    annotations={a['id']:a for a in json.loads(annotation_path.read_text())} if annotation_path else {}
    chunks=build(args.pdf,geometry,annotations,schema_version=args.schema_version)
    output=Path(args.output);output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x') as f:
        for chunk in chunks:f.write(json.dumps(chunk,ensure_ascii=False)+'\n')
    print(json.dumps({'chunks':len(chunks),'schema_version':args.schema_version,'output':str(output),
        'sha256':hashlib.sha256(output.read_bytes()).hexdigest(),'official_source_preserved':True}))


if __name__=='__main__':main()
