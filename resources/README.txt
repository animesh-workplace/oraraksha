OraRaksha - reference data (for the PACKAGE OWNER)
===================================================

install.sh installs the software. The large reference files below are NOT downloaded
automatically; place them in this folder before (or after) installing. Layout:

  resources/
    hg38/
      GRCh38.p14.genome.fa
      GRCh38.p14.genome.fa.amb .ann .bwt .pac .sa     (BWA index)
      GRCh38.p14.genome.fa.fai                        (samtools index)
      GRCh38.p14.genome.dict                          (GATK dictionary)
      af-only-gnomad.hg38.vcf.gz  + .tbi              (GATK resource bundle)
      MANE.GRCh38.v*.summary.txt.gz                   (NCBI MANE summary)
    annovar/       table_annovar.pl convert2annovar.pl annotate_variation.pl ...
    humandb/       ANNOVAR databases (see below)
    mapinsights/   mapinsights  (compiled binary)

1. Genome and indexes
   Place GRCh38.p14.genome.fa in resources/hg38/. After install.sh has finished, run from the
   package folder:
     export PATH="$PWD/env/main/bin:$PATH"
     bwa index resources/hg38/GRCh38.p14.genome.fa
     samtools faidx resources/hg38/GRCh38.p14.genome.fa
     gatk CreateSequenceDictionary -R resources/hg38/GRCh38.p14.genome.fa

2. gnomAD germline resource
   Download af-only-gnomad.hg38.vcf.gz and its .tbi from the GATK resource bundle
   (gs://gatk-best-practices/somatic-hg38/ ; browse via https://console.cloud.google.com/storage/browser/gatk-best-practices/somatic-hg38).
   If the .tbi is missing: gatk IndexFeatureFile -I resources/hg38/af-only-gnomad.hg38.vcf.gz

3. MANE summary
   Download MANE.GRCh38.v*.summary.txt.gz from
   https://ftp.ncbi.nlm.nih.gov/refseq/MANE/MANE_human/current/
   and put it in resources/hg38/. The newest matching file is used automatically.

4. ANNOVAR
   Licensed software. Register and download at https://annovar.openbioinformatics.org
   and unpack its Perl scripts into resources/annovar/.
   NOTE: the ANNOVAR licence must permit redistribution before you share this package
   with anyone else; otherwise each user must download ANNOVAR themselves.

5. ANNOVAR databases (resources/humandb/), buildver hg38:
     annotate_variation.pl -buildver hg38 -downdb -webfrom annovar refGene humandb/
     annotate_variation.pl -buildver hg38 -downdb -webfrom annovar avsnp150 humandb/
     annotate_variation.pl -buildver hg38 -downdb -webfrom annovar clinvar_20210501 humandb/
     annotate_variation.pl -buildver hg38 -downdb -webfrom annovar 1000g2015aug humandb/
     annotate_variation.pl -buildver hg38 -downdb -webfrom annovar gnomad211_exome humandb/
   Required files include: hg38_refGene.txt, hg38_refGeneMrna.fa, hg38_avsnp150.txt,
   hg38_clinvar_20210501.txt, hg38_ALL.sites.2015_08.txt, hg38_AFR..., hg38_AMR..., hg38_EAS...,
   hg38_EUR..., hg38_SAS.sites.2015_08.txt, hg38_gnomad211_exome.txt (+ .idx files).
   (Run annotate_variation.pl from resources/annovar with the env PATH so Perl is found.)

6. MapInsights
   Source: https://github.com/subrata-codeons/mapinsights
   Compile it (run make) and place the binary at resources/mapinsights/mapinsights.
   install.sh makes it executable. If absent, the post-alignment QC step is skipped with a warning.
