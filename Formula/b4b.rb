class B4b < Formula
  desc "Terminal fuzzy finder written in Blood"
  homepage "https://github.com/lesliesrussell/b4b"
  url "https://github.com/lesliesrussell/b4b/releases/download/v0.1.0/b4b-0.1.0-macos-arm64.tar.gz"
  version "0.1.0"
  sha256 "9b7c3dbcd012539506e0976d22328786c260024540499c5859d49813b13511f4"

  depends_on arch: :arm64
  depends_on macos: :sequoia

  def install
    bin.install "b4b"
  end

  test do
    assert_match version.to_s, shell_output("#{bin}/b4b --version")
    assert_equal "target\n", pipe_output("#{bin}/b4b --filter tgt", "miss\ntarget\n")
  end
end
