# vim: set ft=sh:
#!/bin/sh -x

# MDMA - Manage Digital Media Assets

DEBUG=false
EXIFTOOL=$(which exiftool)
EXIFTOOL_ARGS="-api largefilesupport=1"

if [ ! -x "${EXIFTOOL}" ]; then
  echo "This tool requires exiftool!"
  exit 1
fi

debug()
{
  [ "${DEBUG}" = 'true' ] && echo "DEBUG: $1" 1>&2
}

_makeThumbnail()
{
  img=$1
  idx=$2
  ${EXIFTOOL} ${EXIFTOOL_ARGS} \
    -preview:all -b -w "${idx}/%d/%f.jpg" ${img} \
    -execute -tagsfromfile @ -srcfile "${idx}/%d/%f.jpg" ${img} \
    -overwrite_original
}

_isAnnexRepository()
{
  local dir=$1
  git -C ${dir} annex status --fast >/dev/null 2>&1
  local gitstatus=$?

  if [ ${gitstatus} -eq 0 ]; then
    echo true
  else
    echo false
  fi
}

_gitRootDirectory()
{
  dir=$1
  git -C ${dir} rev-parse --show-toplevel
}

_withImage()
{
  img=$1
  shift
  fn=$1
  shift
  params=$@

  ispresent=$(git annex info --fast ${img} | grep 'present' | cut -d' ' -f2)
  if [ ${ispresent} = 'true' ]; then
    ${fn} ${img} ${params}
  else
    git annex get ${img} && ${fn} ${img} ${params}; git annex drop ${img}
  fi
}

usage()
{
  cat << EOF
  $0 [help|import] \$src \$dst
EOF
}

rsyncCopyFile()
{
  local dry_run="${1}"
  local src_filepath="${2}"
  local dst_filepath="${3}"

  debug "rsyncCopyFile(): src_filepath=${src_filepath}"
  debug "rsyncCopyFile(): dst_filepath=${dst_filepath}"

  dry_run_flag=''
  if [ "${dry_run}" = true ]; then
    dry_run_flag='--dry-run'
  fi

  remove_source_files_flag=''
  if [ "${remove_source_files}" = true ]; then
    remove_source_files_flag='--remove-source-files'
  fi

  echo "$(basename ${src_filepath}) => ${dst_filepath}"

  rsync -a -z --info=progress2 \
    ${dry_run_flag} \
    ${remove_source_files_flag} \
    "${src_filepath}" \
    "${dst_filepath}"

  ret="${dstdir_import}"
}

exifFilepath()
{
  file="${1}"
  ext="${file##*.}"
  op='DateTimeOriginal'

  debug "exifFilepath(): file=${file}; ext=${ext}"

  if [ "${ext}" = 'mp4' -o "${ext}" = 'MP4' ]; then
    op='MediaCreateDate'
  fi

  date_spec='%Y/%m/%d/%FT%H-%M-%S%z'
  path_spec="\${${op}}_\${FileName;s/[^0-9]*//;s/\..*//}.\${FileTypeExtension}"
  ${EXIFTOOL} ${EXIFTOOL_ARGS} \
    -d "$date_spec" -p "$path_spec" "$file"
}

updateIndex()
{
  src=${1}
  idx=${2}
  # src=$(readlink -f $1)
  # idx=$(readlink -f $2)

  isrepo=$(_isAnnexRepository ${src})
  if [ ${isrepo} = true ]; then
    echo "${src} is not a git annex repository. Quiting."
    exit 1
  fi

  cd ${src}
  cd $(git rev-parse --show-toplevel)

  raws=$(find ${src} \( -iname '*.arw' -or -iname '*.nef' \) -and -not -path '*/.git*')

  for raw in ${raws}; do
    _withImage ${raw} _makeThumbnail ${idx}
  done
}

generatePreviewView()
{
  dry_run=${1}
  overwrite=${2}
  src=${3}
  dst=${4}

  if [ "x${dst}x" = "xx" ]; then
    case $src in
      *\.arw)
        dst=$(echo ${src} | sed 's/\.arw$/_preview\.jpg/')
        jpg=$(echo ${src} | sed 's/\.arw$/\.jpg/')
        ;;
      *\.dng)
        dst=$(echo ${src} | sed 's/\.dng$/_preview\.jpg/')
        jpg=$(echo ${src} | sed 's/\.dng$/\.jpg/')
        ;;
    esac
  fi

  if [ -f "${jpg}" ]; then
    echo "Found ${jpg} for ${src}. Skipping preview generation."
    return
  fi

  cmd="${EXIFTOOL} ${EXIFTOOL_ARGS} \
         -b -PreviewImage ${src} | \
       convert -quality 50 -scale 50% - ${dst}; \
       ${EXIFTOOL} ${EXIFTOOL_ARGS} \
         -tagsfromfile ${src} -orientation -overwrite_original ${dst}"

  if [ -f "${dst}" -a ! ${overwrite} = true ]; then
    echo "Skipping ${dst} (use --overwrite)"
    return
  fi

  if [ ${dry_run} = true ]; then
    echo ${cmd}
    return
  fi

  echo "Generating ${dst} .."
  eval ${cmd}
}

importCmd() {
  dry_run=$1
  shift 1 2>/dev/null
  src=${1}
  shift 1 2>/dev/null
  dst=${1}

  exts=''
  while [ $# -gt 1 ]; do
    shift 1 2>/dev/null
    exts="${exts} ${1}"
  done

  find_args=
  for ext in ${exts}; do
    find_arg="-iname '*.${ext}'"
    if [ -z "${find_args}" ]; then
      find_args="${find_arg}"
    else
      find_args="${find_args} -or ${find_arg}"
    fi
  done

  is_repo=
  last_git_root_dir=
  last_dst_directory=

  eval find ${src} ${find_args} | while read -r src_filepath; do

    debug "importCmd(): while loop: src_filepath=${src_filepath}"

    dst_filepath="$(realpath -sm "${dst}"/$(exifFilepath "${src_filepath}"))"
    debug "importCmd(): while loop: dst_filepath=${dst_filepath}"
    dst_directory="$(dirname "${dst_filepath}")"
    debug "importCmd(): while loop: dst_directory=${dst_directory}"

    [ ! -d "${dst_directory}" ] && mkdir -p "${dst_directory}"

#     # the dst directory changed..
#     if [ "${dst_directory}" != "${last_dst_directory}" ]; then
#
#       # .. is it a git annex repo?
#       is_repo=$(_isAnnexRepository "${dst_directory}")
#       if [ ${is_repo} = true ]; then
#
#         # get the root directory
#         git_root_dir=$(_gitRootDirectory "${dst_directory}")
#
#         # the root directory changed
#         if [ "${git_root_dir}" != "${last_git_root_dir}" ]; then
#
#           if [ -z "${last_git_root_dir}" ]; then
#             last_git_root_dir="${git_root_dir}"
#           fi
#
#           git -C "${last_git_root_dir}" annex sync
#         fi
#
#         last_git_root_dir="${git_root_dir}"
#       fi
#
#       last_dst_directory="${dst_directory}"
#     fi

    # unlock=false
    # if [ ${dry_run} = false -a ${is_repo} = true -a -L "${dst_filepath}" ]; then
    #   git -C "${dst_directory}" annex unlock "${dst_filepath}"
    #   unlock=true
    # fi

    rsyncCopyFile ${dry_run} "${src_filepath}" "${dst_filepath}"

    xmp_src_filepath="${src_filepath}.xmp"
    if [ -e "${xmp_src_filepath}.xmp" ]; then
      xmp_dst_filepath="${dst_filepath}.xmp"
      rsyncCopyFile ${dry_run} "${src_filepath}" "${dst_filepath}"
    fi

    # if [ ${dry_run} = false -a ${is_repo} = true ]; then
    #   git -C "${dst_directory}" annex add "${dst_filepath}"
    # fi

    # if [ ${unlock} = true ]; then
    #   git -C "${dst_directory}" annex lock "${dst_filepath}"
    # fi

    if [ ${ext} = 'mp4' ]; then
      srt_src_fp="${src_filepath%.MP4}.SRT"

      if [ -e "${srt_src_fp}" ]; then
        srt_dst_fp="${dst_filepath%.mp4}".srt

        # if [ ${unlock} = true ]; then
        #   git -C "${dst_directory}" annex unlock "${srt_dst_fp}"
        # fi

        rsyncCopyFile ${dry_run} "${srt_src_fp}" "${srt_dst_fp}"

        # if [ ${dry_run} = false -a ${is_repo} = true ]; then
        #   git -C "${dst_directory}" annex add "${srt_dst_fp}"
        # fi

        # if [ ${unlock} = true ]; then
        #   git -C "${dst_directory}" annex lock "${srt_dst_fp}"
        # fi
      fi

      thm_path=${src_filepath%/DCIM*}/MISC/THM
      debug "importCmd(): thm_path=${thm_path}"
      scr_src_fn=${src_filepath##*/}
      debug "importCmd(): scr_src_fn1=${scr_src_fn}"
      scr_src_fn=${scr_src_fn%.MP4}.SCR
      debug "importCmd(): scr_src_fn2=${scr_src_fn}"
      # TODO: replace globbing
      scr_src_fp=${thm_path}/*/${scr_src_fn}
      debug "importCmd(): scr_src_fp=${scr_src_fp}"

      if [ -e ${scr_src_fp} ]; then
        scr_dst_fp="${dst_filepath%.mp4}".scr
        debug "importCmd(): scr_dst_fp=${scr_dst_fp}"

        # if [ -e "${scr_dst_fp}" -a ${unlock} = true ]; then
        #   git -C "${dst_directory}" annex unlock "${scr_dst_fp}"
        # fi

        rsyncCopyFile ${dry_run} ${scr_src_fp} "${scr_dst_fp}"

        # if [ ${dry_run} = false -a ${is_repo} = true ]; then
        #   git -C "${dst_directory}" annex add "${scr_dst_fp}"
        # fi

        # if [ ${unlock} = true ]; then
        #   git -C "${dst_directory}" annex lock "${scr_dst_fp}"
        # fi
      fi
    fi

  done

  # if [ ${dry_run} = false -a ${is_repo} = true ]; then
  #   git -C "${last_git_root_dir}" annex sync
  # fi
}

main()
{
  if [ "$1" = "help" -o $# -le 0 ]; then
    usage
    exit 0
  fi

  cmd=$1
  shift

  if [ "$cmd" = "import" ]; then
    dry_run=false
    if [ "$1" = "--dry-run" ]; then
      dry_run=true
      shift
    fi

    preview=false
    if [ "$1" = "--previews" ]; then
      preview=true
      shift
    fi

    if [ $# -ne 3 ]; then
      usage
      exit 1
    fi

    src=${2}
    dst=${3}

    if [ ! -d ${src} ]; then
      echo "src folder (${src}) does not exists"
      exit 1
    fi

    if [ ! -d ${dst} ]; then
      echo "dst folder (${dst}) does not exists"
      exit 1
    fi

    if [ "$1" = "--photos" ]; then

      # preview=false
      # if [ "${2}" = "--previews" ]; then
      #   preview=true
      #   shift
      # fi

      importCmd ${dry_run} "${src}" "${dst}" jpg arw dng nef

    elif [ "$1" = "--videos" ]; then
      importCmd ${dry_run} "${src}" "${dst}" mp4

    fi

  # elif [ "$cmd" = "timelapse" ]; then

  elif [ "$cmd" = "index" ]; then
    if [ $# -ne 3 ]; then
      usage
      exit 1
    fi

    src=${2}
    idx=${3}

    updateIndex ${src} ${idx}

  elif [ "$cmd" = "preview" ]; then
    dry_run=false
    if [ "$cmd" = "--dry-run" ]; then
      dry_run=true
      shift
      cmd=$1
    fi

    if [ $# -lt 2 ]; then
      usage
      exit 1
    fi

    overwrite=false
    if [ "${2}" = "--overwrite" ]; then
      overwrite=true
      shift
    fi

    src=${2}
    dst=${3}

    generatePreviewView ${dry_run} ${overwrite} "${src}" "${dst}"

  else
    usage
    exit 1
  fi
}

main ${@}
