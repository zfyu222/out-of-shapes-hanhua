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
                if ($file.codec -eq 'unityfs-stream') {
                    foreach ($entry in $config.codec_sha256.PSObject.Properties) {
                        $name = $entry.Name
                        if ((Digest (Within $PSScriptRoot $name)) -ne $config.codec_sha256.$name) {
                            throw 'UnityFS 重建工具不完整，请重新解压。'
                        }
                    }
                    Add-Type -Path (Within $PSScriptRoot 'ReleaseBundleCodec.cs')
                    $native = Within $PSScriptRoot 'lz4-local.dll'
                    $prefix = Within $PSScriptRoot 'bundle-prefix.bin'
                    $tail = $null
                    if ($config.codec_sha256.PSObject.Properties['bundle-tail.bin']) {
                        $tail = Within $PSScriptRoot 'bundle-tail.bin'
                    }
                    $originalRaw = Within $deltaStage 'original.raw'
                    $updatedRaw = Within $deltaStage 'updated.raw'
                    [ReleaseBundleCodec]::Extract($source, $originalRaw, $native)
                    & $decoder -d -D -R -s $originalRaw $delta $updatedRaw
                    if ($LASTEXITCODE -ne 0) { throw 'UnityFS 差分重建失败。' }
                    [IO.File]::Delete($originalRaw)
                    [ReleaseBundleCodec]::Assemble($prefix, $updatedRaw, $result, $native, $tail)
                    [IO.File]::Delete($updatedRaw)
                } elseif ($file.codec -eq 'file') {
                    & $decoder -d -D -R -s $source $delta $result
                    if ($LASTEXITCODE -ne 0) { throw '字体资源重建失败。' }
                } else {
                    throw '补丁载荷格式未知。'
                }
                if ((Digest $result) -ne $file.sha256) {
                    throw ('游戏资源重建失败：' + $file.path)
                }
            } finally { $env:XDELTA = $previousOptions }
            $materialized[$file.path] = $result
        }
