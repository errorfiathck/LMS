from django.db import migrations
from pathlib import PurePosixPath

def import_files(apps,schema_editor):
    Resource=apps.get_model('learning','ScriptResource');Library=apps.get_model('learning','LibraryFile')
    for resource in Resource.objects.using(schema_editor.connection.alias).exclude(storage_key='').iterator():
        Library.objects.using(schema_editor.connection.alias).get_or_create(storage_key=resource.storage_key,defaults={'name':resource.title+PurePosixPath(resource.storage_key).suffix,'kind':resource.kind,'mime_type':resource.mime_type,'file_size':resource.file_size})

class Migration(migrations.Migration):
    dependencies=[('learning','0011_libraryfile')]
    operations=[migrations.RunPython(import_files,migrations.RunPython.noop)]
