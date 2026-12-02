"""Fusion metric formulas ported from the thesis's Evaluator.py."""

import math

import numpy as np
from scipy.ndimage import correlate1d
from scipy.signal import convolve2d
from skimage.metrics import structural_similarity


def entropy(fused):
    counts = np.bincount(np.round(fused).astype(np.uint8).ravel())
    probabilities = counts[counts > 0] / fused.size
    return -np.sum(probabilities * np.log2(probabilities))


def spatial_frequency(fused):
    horizontal = np.diff(fused, axis=1)
    vertical = np.diff(fused, axis=0)
    return np.sqrt(np.mean(horizontal**2) + np.mean(vertical**2))


def average_gradient(fused):
    dx, dy = np.empty_like(fused), np.empty_like(fused)
    dx[:, 0] = fused[:, 1] - fused[:, 0]
    dx[:, -1] = fused[:, -1] - fused[:, -2]
    dx[:, 1:-1] = (fused[:, 2:] - fused[:, :-2]) / 2
    dy[0, :] = fused[1, :] - fused[0, :]
    dy[-1, :] = fused[-1, :] - fused[-2, :]
    dy[1:-1, :] = (fused[2:, :] - fused[:-2, :]) / 2
    return np.mean(np.sqrt((dx**2 + dy**2) / 2))


def _mutual_information(first, second):
    # The rounded grayscale inputs are 8-bit labels. The joint histogram gives
    # the same discrete mutual information in nats as mutual_info_score.
    indices = first.astype(np.int32).ravel() * 256 + second.astype(np.int32).ravel()
    counts = np.bincount(indices, minlength=256 * 256).reshape(256, 256)
    rows, columns = counts.nonzero()
    joint = counts[rows, columns].astype(np.float64)
    independent = counts.sum(axis=1)[rows] * counts.sum(axis=0)[columns].astype(np.float64)
    score = np.sum(joint / first.size * np.log(joint * first.size / independent))
    return max(0.0, score)


def mutual_information(fused, infrared, visible):
    return _mutual_information(fused, infrared) + _mutual_information(fused, visible)


def mean_squared_error(fused, infrared, visible):
    return (np.mean((infrared - fused) ** 2) + np.mean((visible - fused) ** 2)) / 2


def _correlation(first, second):
    centered_first = first - np.mean(first)
    centered_second = second - np.mean(second)
    return np.sum(centered_first * centered_second) / np.sqrt(
        np.sum(centered_first**2) * np.sum(centered_second**2)
    )


def correlation_coefficient(fused, infrared, visible):
    return (_correlation(infrared, fused) + _correlation(visible, fused)) / 2


def peak_snr(fused, infrared, visible):
    return 10 * np.log10(np.max(fused) ** 2 / mean_squared_error(fused, infrared, visible))


def sum_correlations_differences(fused, infrared, visible):
    return _correlation(infrared, fused - visible) + _correlation(visible, fused - infrared)


def _gaussian_kernel(size):
    radius = size // 2
    coordinates = np.arange(-radius, radius + 1)
    kernel = np.exp(-coordinates**2 / (2 * (size / 5.0) ** 2))
    return kernel / kernel.sum()


def _valid_gaussian(image, kernel):
    # The reference Gaussian is separable. Cropping removes its padded border.
    radius = kernel.size // 2
    rows = correlate1d(image, kernel, axis=0, output=np.float64)
    blurred = correlate1d(rows[radius:-radius], kernel, axis=1)
    return blurred[:, radius:-radius]


def _vif(reference, fused):
    noise_variance, epsilon = 2, 1e-10
    numerator, denominator = 0.0, 0.0
    for scale, size in enumerate((17, 9, 5, 3)):
        window = _gaussian_kernel(size)
        if scale:
            reference = _valid_gaussian(reference, window)[::2, ::2]
            fused = _valid_gaussian(fused, window)[::2, ::2]

        ref_mean = _valid_gaussian(reference, window)
        fused_mean = _valid_gaussian(fused, window)
        ref_variance = np.maximum(_valid_gaussian(reference**2, window) - ref_mean**2, 0)
        fused_variance = np.maximum(_valid_gaussian(fused**2, window) - fused_mean**2, 0)
        covariance = _valid_gaussian(reference * fused, window) - ref_mean * fused_mean
        gain = covariance / (ref_variance + epsilon)
        residual = fused_variance - gain * covariance
        low_ref = ref_variance < epsilon
        gain[low_ref] = 0
        residual[low_ref] = fused_variance[low_ref]
        ref_variance[low_ref] = 0
        low_fused = fused_variance < epsilon
        gain[low_fused] = 0
        residual[low_fused] = 0
        negative = gain < 0
        residual[negative] = fused_variance[negative]
        gain[negative] = 0
        residual = np.maximum(residual, epsilon)

        numerator += np.sum(np.log10(1 + gain**2 * ref_variance / (residual + noise_variance)))
        denominator += np.sum(np.log10(1 + ref_variance / noise_variance))
    ratio = numerator / denominator
    return 1.0 if np.isnan(ratio) else ratio


def visual_information_fidelity(fused, infrared, visible):
    return _vif(infrared, fused) + _vif(visible, fused)


def _gradient(image):
    horizontal = np.array([[-1, 0, 1], [-2, 0, 2], [-1, 0, 1]], dtype=np.float32)
    vertical = np.array([[1, 2, 1], [0, 0, 0], [-1, -2, -1]], dtype=np.float32)
    dx = convolve2d(image, horizontal, mode="same")
    dy = convolve2d(image, vertical, mode="same")
    magnitude = np.sqrt(dx**2 + dy**2)
    angle = np.full_like(image, math.pi / 2)
    nonzero = dx != 0
    angle[nonzero] = np.arctan(dy[nonzero] / dx[nonzero])
    return magnitude, angle


def _edge_preservation(source, fused):
    source_gradient, source_angle = source
    fused_gradient, fused_angle = fused
    ratio = fused_gradient.copy()
    higher = source_gradient > fused_gradient
    lower = source_gradient < fused_gradient
    ratio[higher] = fused_gradient[higher] / source_gradient[higher]
    ratio[lower] = source_gradient[lower] / fused_gradient[lower]
    angle = 1 - np.abs(source_angle - fused_angle) / (math.pi / 2)
    quality_gradient = 0.9994 / (1 + np.exp(-15 * (ratio - 0.5)))
    quality_angle = 0.9879 / (1 + np.exp(-22 * (angle - 0.8)))
    return quality_gradient * quality_angle


def qabf(fused, infrared, visible):
    first, second, result = _gradient(infrared), _gradient(visible), _gradient(fused)
    weighted = _edge_preservation(first, result) * first[0] + _edge_preservation(second, result) * second[0]
    return np.sum(weighted) / np.sum(first[0] + second[0])


def source_ssim(fused, infrared, visible):
    return structural_similarity(fused, infrared, data_range=255) + structural_similarity(
        fused, visible, data_range=255
    )


FUNCTIONS = {
    "en": entropy,
    "sd": np.std,
    "sf": spatial_frequency,
    "ag": average_gradient,
    "mi": mutual_information,
    "mse": mean_squared_error,
    "cc": correlation_coefficient,
    "psnr": peak_snr,
    "scd": sum_correlations_differences,
    "viff": visual_information_fidelity,
    "qabf": qabf,
    "ssim": source_ssim,
}
