        $materialized = @{}
        $decoder = Within $PSScriptRoot 'xdelta3.exe'
        if ((Digest $decoder) -ne $config.decoder_sha256) {
            throw '补丁工具不完整，请重新解压。'
        }
        foreach ($file in $manifest.files) {
            $target = Within $root $file.path
            $delta = Within $root $file.archive_path
            if ((Digest $delta) -ne $file.archive_sha256) { throw '补丁文件不完整，请重新解压。' }
            $current = Digest $target
            if ($current -eq $file.sha256) { continue }
            $source = $target
            if ($current -ne $file.source_sha256) {
                $source = Within $stateDir ('original/' + $file.path)
                if ((Digest $source) -ne $file.source_sha256) {
                    throw ('游戏文件与支持的版本不匹配：' + $file.path)
                }
            }
            $result = Within $deltaStage ($file.id + '.bin')
            $previousOptions = $env:XDELTA
            try {
                $env:XDELTA = $null
                & $decoder -d -D -R -s $source $delta $result
                if ($LASTEXITCODE -ne 0 -or (Digest $result) -ne $file.sha256) {
                    throw ('游戏资源重建失败：' + $file.path)
                }
            } finally { $env:XDELTA = $previousOptions }
            $materialized[$file.path] = $result
        }
